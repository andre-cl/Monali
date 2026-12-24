"""Configuración de los canales, mensaje de prueba y suscripción por Telegram."""

import datetime as dt
import json
import logging
import secrets
from typing import Any
from zoneinfo import ZoneInfo

from django.db import transaction
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.translation import gettext as _

from apps.audit.services import record
from apps.crypto.master import decrypt_server, encrypt_server
from apps.notifications.channels import CHANNELS, ChannelError, Message, NotificationChannel, Telegram
from apps.notifications.models import ChannelConfig, Delivery, MessageTemplate, TelegramInvite
from apps.notifications.templates import EVENTOS, VARIABLES, por_defecto, render, variables_invalidas
from apps.orgs.models import Organization
from apps.orgs.services import hash_token
from apps.patients.models import Patient
from apps.patients.services import get_data, set_data
from apps.scheduling.models import Appointment, BookingRequest

log = logging.getLogger(__name__)
INVITE_DAYS = 7


def _context(org: Organization, kind: str) -> str:
    return f"avisos:{org.pk}:{kind}"


def _row(org: Organization, kind: str) -> ChannelConfig | None:
    row: ChannelConfig | None = ChannelConfig.unscoped.filter(organization=org, kind=kind).first()
    return row


def config(org: Organization, kind: str) -> dict[str, Any]:
    row = _row(org, kind)
    if row is None:
        return {}
    data: dict[str, Any] = json.loads(decrypt_server(bytes(row.config_env), _context(org, kind)))
    return data


def _store(org: Organization, kind: str, data: dict[str, Any], enabled: bool | None = None) -> None:
    env = encrypt_server(json.dumps(data, ensure_ascii=False).encode(), _context(org, kind))
    defaults: dict[str, Any] = {"config_env": env}
    if enabled is not None:
        defaults["enabled"] = enabled
    ChannelConfig.unscoped.update_or_create(organization=org, kind=kind, defaults=defaults)


def save(org: Organization, kind: str, enabled: bool, values: dict[str, str]) -> None:
    """Un secreto vacío conserva el guardado: la interfaz nunca lo recibe para reenviarlo."""
    cls = CHANNELS[kind]
    data = config(org, kind)  # conserva lo interno, como el offset de Telegram
    for name in cls.fields:
        value = str(values.get(name) or "").strip()
        if value or name not in cls.secrets:
            data[name] = value
    if enabled:
        cls(data)  # ChannelError si la forma no sirve
    _store(org, kind, data, enabled)


def public_view(org: Organization, kind: str) -> dict[str, Any]:
    cls, row, data = CHANNELS[kind], _row(org, kind), config(org, kind)
    return {
        "canal": kind,
        "activo": bool(row and row.enabled),
        "campos": [{"nombre": f, "secreto": f in cls.secrets} for f in cls.fields],
        "valores": {f: data[f] for f in cls.fields if f not in cls.secrets and f in data},
        "guardados": [f for f in cls.fields if f in cls.secrets and data.get(f)],
    }


def channel(org: Organization, kind: str) -> NotificationChannel:
    row = _row(org, kind)
    if row is None or not row.enabled:
        raise ChannelError(
            _("Ese canal no está activo. Un administrador lo activa en Configuración, Canales de aviso.")
        )
    return CHANNELS[kind](config(org, kind))


def send_test(org: Organization, kind: str, to: str) -> dict[str, str]:
    """Valida con el servicio y, si hay destino, envía. Telegram sin destino solo valida:
    la persona no conoce su chat_id; lo prueba suscribiéndose con un paciente de ejemplo."""
    ch = channel(org, kind)
    ch.validate()
    out = {"link": ""}
    if isinstance(ch, Telegram):
        out["bot"] = ch.bot_username()
    if to.strip():
        text = _("Mensaje de prueba de Monali para %(org)s.") % {"org": org.name}
        # hello_world es la plantilla que Meta trae aprobada en el número de prueba.
        message = Message(
            text=text, subject=_("Prueba de Monali"), wa_template="hello_world", wa_lang="en_US"
        )
        out["link"] = ch.send(to.strip(), message).link
    return out


def telegram_invite(patient: Patient) -> str:
    bot = channel(patient.organization, "telegram")
    assert isinstance(bot, Telegram)  # noqa: S101  # nosec B101  # CHANNELS["telegram"] es Telegram
    username = bot.bot_username()
    token = secrets.token_urlsafe(16)  # 128 bits; Telegram acepta [A-Za-z0-9_-] en start
    TelegramInvite.objects.create(
        organization=patient.organization,
        patient=patient,
        token_hash=hash_token(token),
        expires_at=timezone.now() + dt.timedelta(days=INVITE_DAYS),
    )
    return f"https://t.me/{username}?start={token}"


def _subscribe(org: Organization, token: str, chat_id: str) -> bool:
    with transaction.atomic():
        invite = (
            TelegramInvite.objects.select_for_update()
            .filter(token_hash=hash_token(token), used_at__isnull=True, expires_at__gt=timezone.now())
            .first()
        )
        patient = (
            Patient.objects.filter(pk=invite.patient_id).first() if invite else None
        )  # sin bloqueados ARCO
        if invite is None or patient is None:
            return False
        data = get_data(patient)
        data["telegram"] = chat_id
        set_data(patient, data)
        patient.save(update_fields=["data_env"])
        invite.used_at = timezone.now()
        invite.save(update_fields=["used_at"])
        record("pacientes.telegram_suscrito", organization_id=org.pk, obj=patient)
    return True


def poll_telegram(org: Organization) -> int:
    """Lee los mensajes nuevos del bot y suscribe a quien abrió su deep link. Necesita la
    organización activa. Devuelve cuántos se suscribieron."""
    row = _row(org, "telegram")
    if row is None or not row.enabled:
        return 0
    data = config(org, "telegram")
    bot = Telegram(data)
    subscribed = 0
    for update in bot.updates(int(data.get("offset", 0))):
        data["offset"] = int(update["update_id"]) + 1
        message = update.get("message") or {}
        text, chat = str(message.get("text", "")), str(message.get("chat", {}).get("id", ""))
        if not text.startswith("/start ") or not chat:
            continue
        ok = _subscribe(org, text.removeprefix("/start ").strip(), chat)
        subscribed += ok
        reply = (
            _("Listo. Aquí recibirás los avisos de %(org)s.") % {"org": org.name}
            if ok
            else _("Este link ya no es válido. Pide uno nuevo a tu consultorio.")
        )
        try:
            bot.send(chat, Message(text=reply))
        except ChannelError:
            log.warning("No se pudo responder en Telegram al suscribir")
    _store(org, "telegram", data)  # el offset, para no volver a leer los mismos
    return subscribed


# Canal y campo del contacto que lo usa, en orden de preferencia.
CONTACTO_POR_CANAL = (("telegram", "telegram"), ("email", "email"), ("whatsapp", "telefono"))


def seal_contacto(org: Organization, contacto: dict[str, str], datos: dict[str, str] | None = None) -> bytes:
    """El destino de un aviso pendiente y las variables del mensaje viajan cifrados: el worker
    los descifra al enviar y la entrega los borra al cerrarse."""
    sobre = {"contacto": contacto, "datos": datos or {}}
    return encrypt_server(json.dumps(sobre).encode(), f"avisos:{org.pk}:entrega")


def _abrir(org: Organization, sealed: bytes) -> dict[str, Any]:
    sobre: dict[str, Any] = json.loads(decrypt_server(sealed, f"avisos:{org.pk}:entrega"))
    if not isinstance(sobre.get("contacto"), dict):  # encolada por una versión anterior: solo el contacto
        sobre = {"contacto": sobre, "datos": {}}
    return sobre


def open_contacto(org: Organization, sealed: bytes) -> dict[str, str]:
    contacto: dict[str, str] = _abrir(org, sealed)["contacto"]
    return contacto


def open_datos(org: Organization, sealed: bytes) -> dict[str, str]:
    datos: dict[str, str] = _abrir(org, sealed)["datos"]
    return datos


def datos_aviso(cita: Appointment | BookingRequest) -> dict[str, str]:
    """Variables de la cita para el mensaje, en la zona y el idioma de la clínica.
    Una solicitud todavía no tiene sala."""
    local = timezone.localtime(cita.start, ZoneInfo(cita.organization.time_zone))
    room = getattr(cita, "room", None)
    return {
        "fecha": date_format(local, "DATE_FORMAT"),
        "hora": date_format(local, "H:i"),
        "terapeuta": cita.therapist.full_name,
        "sala": room.name if room else "",
        "direccion": room.location.address if room else "",
    }


def notify(
    org: Organization,
    evento: str,
    contacto: dict[str, Any],
    *,
    ref: str = "",
    datos: dict[str, str] | None = None,
) -> Delivery:
    """Registra el aviso y lo encola solo si la operación que lo originó se confirma. Del
    contacto solo viajan los medios de envío y el primer nombre: los apellidos no salen de la
    capa clínica."""
    apagados = set(contacto.get("avisos_off") or [])  # el paciente eligió no recibir por ahí
    campos = {campo for kind, campo in CONTACTO_POR_CANAL if kind not in apagados}
    medios = {k: str(v) for k, v in contacto.items() if k in campos and v}
    nombre = str(contacto.get("nombres") or "").split()
    variables = {**(datos or {}), "paciente": nombre[0] if nombre else ""}
    sealed = seal_contacto(org, medios, {k: v for k, v in variables.items() if v})
    delivery: Delivery = Delivery.unscoped.create(
        organization=org, evento=evento, estado="pendiente", referencia=ref, to_env=sealed
    )
    transaction.on_commit(lambda: _enqueue(delivery.pk))
    return delivery


def _enqueue(delivery_id: int) -> None:
    from apps.notifications.tasks import enviar_aviso  # import tardío: tasks importa este módulo

    enviar_aviso.enqueue(delivery_id)


def recordar_citas(org: Organization, now: dt.datetime) -> int:
    """Avisa de las citas confirmadas que empiezan entre 23 y 25 h. Lo corre un barrido cada
    15 min: cada cita avisa una vez por horario porque la referencia (cita + inicio) queda en la
    entrega; si se reprograma y vuelve a caer en la ventana, avisa del horario nuevo."""
    citas = list(
        Appointment.unscoped.filter(
            organization=org,
            status=Appointment.Status.CONFIRMADA,
            start__gte=now + dt.timedelta(hours=23),
            start__lt=now + dt.timedelta(hours=25),
            patient__blocked_at__isnull=True,  # ARCO: nadie escribe a un bloqueado
        ).select_related("patient", "therapist", "room__location", "organization")
    )
    refs = {cita.pk: f"{cita.uid}:{int(cita.start.timestamp())}" for cita in citas}
    # Solo las entregas de estas citas: el historial de avisos crece sin fin.
    avisadas = set(
        Delivery.unscoped.filter(
            organization=org, evento="recordatorio_24h", referencia__in=refs.values()
        ).values_list("referencia", flat=True)
    )
    enviados = 0
    for cita in citas:
        if refs[cita.pk] in avisadas:
            continue
        notify(org, "recordatorio_24h", get_data(cita.patient), ref=refs[cita.pk], datos=datos_aviso(cita))
        enviados += 1
    return enviados


def _cerrar(delivery: Delivery, estado: str, canal: str, error: str) -> str:
    delivery.estado, delivery.canal, delivery.error = estado, canal, error
    delivery.to_env = None  # el destino no sobrevive al envío
    delivery.sent_at = timezone.now() if estado == "enviado" else None
    delivery.save(update_fields=["estado", "canal", "error", "to_env", "sent_at"])
    if estado in ("enviado", "fallo"):
        record(
            f"avisos.{'enviado' if estado == 'enviado' else 'fallo'}",
            organization_id=delivery.organization_id,
            data={"canal": canal, "evento": delivery.evento},
        )
    return estado


def entregar(delivery_id: int) -> str:
    """Envía un aviso pendiente por el primer canal activo que tenga el contacto."""
    delivery = Delivery.unscoped.select_related("organization").filter(pk=delivery_id).first()
    if delivery is None or delivery.estado != "pendiente" or delivery.to_env is None:
        return "omitido"
    org = delivery.organization
    sobre = _abrir(org, bytes(delivery.to_env))
    contacto, datos = sobre["contacto"], sobre["datos"]
    for kind, campo in CONTACTO_POR_CANAL:
        if not contacto.get(campo):
            continue
        if not ChannelConfig.unscoped.filter(organization=org, kind=kind, enabled=True).exists():
            continue
        try:
            channel(org, kind).send(contacto[campo], render(org, delivery.evento, datos))
        except ChannelError as exc:
            return _cerrar(delivery, "fallo", kind, str(exc)[:120])
        return _cerrar(delivery, "enviado", kind, "")
    return _cerrar(delivery, "sin_canal", "", "")


def mensajes(org: Organization) -> list[dict[str, str]]:
    """Cada evento con el texto propio (vacío si no hay) y el de por defecto."""
    propios = {m.evento: m for m in MessageTemplate.unscoped.filter(organization=org)}
    out = []
    for evento in EVENTOS:
        asunto, cuerpo = por_defecto(evento, org.name)
        propio = propios.get(evento)
        out.append(
            {
                "evento": evento,
                "asunto": propio.asunto if propio else "",
                "cuerpo": propio.cuerpo if propio else "",
                "asunto_defecto": asunto,
                "cuerpo_defecto": cuerpo,
            }
        )
    return out


def guardar_mensaje(org: Organization, evento: str, asunto: str, cuerpo: str) -> dict[str, str]:
    """Los dos vacíos borran el texto propio: el aviso vuelve al de por defecto."""
    asunto, cuerpo = asunto.strip(), cuerpo.strip()
    malas = variables_invalidas(asunto) + variables_invalidas(cuerpo)
    if malas:
        raise ChannelError(
            _("Estas variables no existen: %(malas)s. Puedes usar: %(validas)s.")
            % {"malas": ", ".join(malas), "validas": ", ".join(f"{{{v}}}" for v in VARIABLES)}
        )
    if len(asunto) > 200 or len(cuerpo) > 1000:
        raise ChannelError(_("El asunto admite 200 caracteres y el mensaje 1000."))
    if asunto or cuerpo:
        MessageTemplate.unscoped.update_or_create(
            organization=org, evento=evento, defaults={"asunto": asunto, "cuerpo": cuerpo}
        )
    else:
        MessageTemplate.unscoped.filter(organization=org, evento=evento).delete()
    return next(m for m in mensajes(org) if m["evento"] == evento)
