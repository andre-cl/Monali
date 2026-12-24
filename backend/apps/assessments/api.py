"""/api/pruebas: las pruebas psicológicas visibles, sus versiones y mis interruptores; y
/api/expedientes/{uid}/pruebas: aplicar y listar resultados (fase 8b).

Se guardan como Template con kind=prueba: mismo versionado de solo inserción que las
plantillas de nota. La calificación corre en el cliente (frontend/src/assessments/score.ts),
porque las respuestas viajan cifradas y el servidor no las lee. Del resultado el servidor solo
sabe la prueba, la fecha y si trae alerta.
"""

import ipaddress
import secrets
import uuid
from datetime import timedelta
from typing import Any
from urllib.parse import urlsplit

import yaml
from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Q, QuerySet
from django.http import Http404, HttpRequest
from django.utils import timezone
from django.utils.translation import gettext as _
from ninja import Field, Router, Schema
from ninja.throttling import SimpleRateThrottle

from apps.assessments.models import RemoteLink, Result
from apps.assessments.services import check_switches, disabled_for
from apps.audit.services import client_ip
from apps.audit.services import record as audit
from apps.crypto import envelope as env
from apps.crypto import services as crypto_services
from apps.crypto.envelope import CryptoError
from apps.crypto.keys import b64e
from apps.orgs.models import Membership
from apps.orgs.permissions import DeniedError, public, requires
from apps.orgs.scope import activate
from apps.orgs.services import hash_token
from apps.patients.services import mark_attended
from apps.records.api import _access, _decode, _envelope_key_id, _hidden, _org, _writable_latest
from apps.records.api import router as records_router
from apps.records.models import Attachment, Record, RecordPatient
from apps.scheduling.models import Appointment
from apps.templates_engine.models import Template, TemplateVersion
from apps.templates_engine.services import add_version
from apps.templates_engine.validation import ASSESSMENT, TemplateError, parse_template

router = Router(tags=["pruebas"])
public_router = Router(tags=["pruebas remotas"])  # /api/p: el paciente, sin sesión (fase 8c)


class ResultIn(Schema):
    sobre: str  # {respuestas, puntajes, alertas}, cifrado con la llave del expediente
    prueba: int
    version_prueba: int
    con_alerta: bool
    adjunto: uuid.UUID | None = None  # el escaneo de una prueba en papel, ya subido (fase 8d)
    cita: uuid.UUID | None = None  # la cita en que se aplicó


class LinkBase(Schema):
    uid: uuid.UUID  # lo genera el navegador: con él deriva el par X25519 del link
    key_id: str  # la versión de la llave del expediente de la que derivó
    llave_publica: str
    dias: int = Field(7, ge=1, le=30)


class LinkIn(LinkBase):
    prueba: int
    cita: uuid.UUID | None = None


class RemoteIn(Schema):
    uid: uuid.UUID
    sobre: str  # sealed box a la pública del link
    con_alerta: bool  # lo dice el navegador del paciente (límite conocido)


class SwitchesIn(Schema):
    desactivadas: list[str]


class DefinitionIn(Schema):
    definicion: dict[str, Any]  # lo que arma el constructor; se valida como cualquier YAML


class ArchiveIn(Schema):
    archivada: bool


def _visible(request: HttpRequest, archived: bool = False) -> "QuerySet[Template]":
    org_id = request.membership.organization_id  # type: ignore[attr-defined]
    return Template.visible_to(org_id, Template.Kind.PRUEBA).filter(archived_at__isnull=not archived)


def _latest(template: Template) -> TemplateVersion:
    version: TemplateVersion = template.versions.order_by("-version").first()  # type: ignore[assignment]
    return version  # nace con su versión 1 en la misma transacción


@router.get("")
@requires("pruebas.ver")
def list_assessments(request: HttpRequest, archivadas: bool = False) -> list[dict[str, Any]]:
    off = disabled_for(request.membership)  # type: ignore[attr-defined]
    out = []
    for template in _visible(request, archivadas).order_by("organization_id", "key"):
        latest = _latest(template)
        item = {
            "id": template.pk,
            "clave": template.key,
            "nombre": latest.definition["nombre"],
            "incluida": template.builtin,
            "version": latest.version,
            "activa": template.key not in off,
        }
        if "licencia" in latest.definition:  # solo la traen las incluidas
            item["licencia"] = latest.definition["licencia"]
        out.append(item)
    return out


# --- Pruebas personalizadas (fase 8d): el constructor manda JSON; se guarda como YAML ---


def _source_of(body: DefinitionIn) -> tuple[str, dict[str, Any]]:
    """El YAML que se guarda (y se puede compartir) y su definición ya validada."""
    source = yaml.safe_dump(body.definicion, allow_unicode=True, sort_keys=False, width=100)
    try:
        return source, parse_template(source, ASSESSMENT)
    except TemplateError as exc:
        raise DeniedError(
            400,
            "prueba",
            _("La prueba tiene errores."),
            {"errores": [{"linea": e.line, "mensaje": e.message} for e in exc.errors]},
        ) from exc


def _own(request: HttpRequest, template_id: int) -> Template:
    template = Template.visible_to(_org(request).pk, Template.Kind.PRUEBA).filter(pk=template_id).first()
    if template is None:
        raise Http404
    if template.builtin:
        raise DeniedError(403, "incluida", _("Las pruebas incluidas no se editan; crea una copia."))
    return template


def _version_out(version: TemplateVersion) -> dict[str, Any]:
    template = version.template
    return {
        "id": template.pk,
        "clave": template.key,
        "incluida": template.builtin,
        "archivada": template.archived_at is not None,
        "version": version.version,
        "fuente": version.source,
        "definicion": version.definition,
    }


@router.post("")
@requires("plantillas.editar")
def create_assessment(request: HttpRequest, body: DefinitionIn) -> dict[str, Any]:
    source, definition = _source_of(body)
    key, org = definition["clave"], _org(request)
    taken = _("Ya hay una prueba o plantilla con la clave '%(clave)s'.") % {"clave": key}
    # La clave es única entre notas y pruebas: la de una incluida tampoco se puede repetir.
    if Template.objects.filter(Q(organization=org) | Q(organization__isnull=True), key=key).exists():
        raise DeniedError(409, "clave", taken)
    try:
        with transaction.atomic():
            template = Template.objects.create(organization=org, key=key, kind=Template.Kind.PRUEBA)
            version = add_version(template, source, definition, request.user.pk)
    except IntegrityError as exc:  # otra petición la creó al mismo tiempo
        raise DeniedError(409, "clave", taken) from exc
    audit("pruebas.alta", request=request, obj=template, data={"clave": key})
    return _version_out(version)


@router.get("/{int:template_id}")
@requires("pruebas.ver")
def get_assessment(request: HttpRequest, template_id: int) -> dict[str, Any]:
    """La última versión, para el constructor (también archivada: se puede reactivar)."""
    template = (_visible(request) | _visible(request, archived=True)).filter(pk=template_id).first()
    if template is None:
        raise Http404
    return _version_out(_latest(template))


@router.post("/{int:template_id}/versiones")
@requires("plantillas.editar")
def new_assessment_version(request: HttpRequest, template_id: int, body: DefinitionIn) -> dict[str, Any]:
    template = _own(request, template_id)
    source, definition = _source_of(body)
    if definition["clave"] != template.key:
        raise DeniedError(400, "clave", _("La clave de una prueba no cambia; crea otra prueba."))
    with transaction.atomic():
        Template.objects.select_for_update().get(pk=template.pk)  # dos versiones a la vez: una espera
        version = add_version(template, source, definition, request.user.pk)
    audit("pruebas.version", request=request, obj=template, data={"version": version.version})
    return _version_out(version)


@router.patch("/{int:template_id}")
@requires("plantillas.editar")
def archive_assessment(request: HttpRequest, template_id: int, body: ArchiveIn) -> dict[str, Any]:
    template = _own(request, template_id)
    template.archived_at = timezone.now() if body.archivada else None
    template.save(update_fields=["archived_at"])
    audit("pruebas.archivar", request=request, obj=template, data={"archivada": body.archivada})
    return _version_out(_latest(template))


@router.get("/mis-interruptores")
@requires("pruebas.ver")
def my_switches(request: HttpRequest) -> dict[str, list[str]]:
    return {"desactivadas": request.membership.pruebas_desactivadas}  # type: ignore[attr-defined]


@router.put("/mis-interruptores")
@requires("pruebas.ver")
def set_my_switches(request: HttpRequest, body: SwitchesIn) -> dict[str, list[str]]:
    member: Membership = request.membership  # type: ignore[attr-defined]
    keys = check_switches(member.organization_id, body.desactivadas)
    Membership.objects.filter(pk=member.pk).update(pruebas_desactivadas=keys)
    audit("pruebas.interruptores", request=request, data={"desactivadas": keys})
    return {"desactivadas": keys}


@router.get("/{template_id}/versiones/{version}")
@requires("pruebas.ver")
def get_version(request: HttpRequest, template_id: int, version: int) -> dict[str, Any]:
    # También archivadas: el historial de un expediente lee cada resultado con su versión.
    template = (_visible(request) | _visible(request, archived=True)).filter(pk=template_id).first()
    found = template.versions.filter(version=version).first() if template else None
    if found is None:
        raise Http404
    return {
        "id": template_id,
        "version": found.version,
        "version_id": found.pk,
        "definicion": found.definition,
    }


# --- Resultados, bajo /api/expedientes (config/api.py importa este módulo) ---


def _result_out(result: Result) -> dict[str, Any]:
    version = result.template_version
    return {
        "uid": result.uid,
        "prueba": version.template_id,
        "clave": version.template.key,
        "version_prueba": version.version,
        "sobre": b64e(bytes(result.env)),
        "con_alerta": result.has_alert,
        "origen": result.origin,
        "autor": result.author_id,
        "fecha": result.applied_at,
        "adjunto": result.attachment_uid,
        "cita": result.appointment_uid,
    }


def _check_appointment(record: Record, appointment_uid: uuid.UUID | None) -> None:
    """La cita debe ser de un paciente de este expediente (y de la organización activa)."""
    if appointment_uid is None:
        return
    patients = RecordPatient.objects.filter(record=record).values("patient_id")
    if not Appointment.objects.filter(uid=appointment_uid, patient_id__in=patients).exists():
        raise DeniedError(400, "cita", _("Esa cita no es de este expediente."))


@records_router.get("/{uid}/pruebas")
@requires("pruebas.ver")
def list_results(request: HttpRequest, uid: uuid.UUID) -> list[dict[str, Any]]:
    record, _latest = _access(request, uid)
    # shortcut: sin paginar; con cientos de resultados por expediente, paginar por fecha.
    results = (
        Result.objects.filter(record=record)
        .select_related("template_version__template")
        .order_by("applied_at", "id")
    )
    out = [_result_out(r) for r in results]
    audit("pruebas.ver", request=request, obj=record, data={"resultados": len(out)})
    return out


def _complete(request: HttpRequest, org_id: int, appointment_uid: uuid.UUID | None) -> None:
    """Aplicar la prueba es atender la cita (fase 8d): solicitada o confirmada pasa a completada.
    UPDATE condicionado y no scheduling.services.change(): la hora no cambia, así que no hay choque
    ni horario que revisar, y una cancelación al mismo tiempo gana sin pisarla."""
    if appointment_uid is None:
        return
    found = Appointment.unscoped.filter(organization_id=org_id, uid=appointment_uid)
    open_ = found.filter(status__in=[Appointment.Status.SOLICITADA, Appointment.Status.CONFIRMADA])
    # Precio del tipo al completar (fase 11a): se congela aquí para que los ingresos no cambien después.
    precio = found.values_list("type__price", flat=True).first()
    if not open_.update(status=Appointment.Status.COMPLETADA, price=precio, updated_at=timezone.now()):
        return
    appt = found.get()
    mark_attended([appt.patient_id], appt.start)
    audit(
        "agenda.editar",
        request=request,
        organization_id=org_id,
        obj=appt,
        data={"campos": ["estado"], "estado": appt.status, "por": "prueba"},
    )


# --- Aplicación remota (fase 8c). Antes de POST /{uid}/pruebas/{resultado}: si no,
# "links" caería en esa ruta. ---


def _link_out(link: RemoteLink) -> dict[str, Any]:
    version = link.template_version
    return {
        "uid": link.uid,
        "prueba": version.template_id,
        "clave": version.template.key,
        "version_prueba": version.version,
        "autor": link.author_id,
        "caduca": link.expires_at,
        "creado": link.created_at,
        "cita": link.appointment_uid,
    }


@records_router.post("/{uid}/pruebas/links")
@requires("pruebas.aplicar")
def create_link(request: HttpRequest, uid: uuid.UUID, body: LinkIn) -> dict[str, Any]:
    """Link de un solo uso. El token se muestra solo esta vez; se guarda su hash."""
    record, _latest = _access(request, uid)
    template = _visible(request).filter(pk=body.prueba).first()
    if template is None:
        raise DeniedError(400, "prueba", _("Esa prueba no existe."))
    if {template.key, "remota"} & disabled_for(request.membership):  # type: ignore[attr-defined]
        raise DeniedError(409, "desactivada", _("Esta prueba o la aplicación remota están desactivadas."))
    _check_appointment(record, body.cita)
    version = template.versions.order_by("-version")[0]  # una plantilla visible siempre tiene versión
    link, sent = new_link(
        request,
        record,
        version,
        body,
        path="p",
        action="pruebas.link_crear",
        data={"prueba": template.key},
        appointment_uid=body.cita,
    )
    return {**_link_out(link), **sent}


def new_link(
    request: HttpRequest,
    record: Record,
    version: TemplateVersion,
    body: LinkBase,
    *,
    path: str,
    action: str,
    data: dict[str, Any],
    appointment_uid: uuid.UUID | None = None,
) -> tuple[RemoteLink, dict[str, Any]]:
    """Crea el link (pruebas en /p, consentimientos en /c) y devuelve el token, que solo se ve
    esta vez: se guarda su hash."""
    public_key = _decode(body.llave_publica)
    if len(public_key) != 32:
        raise DeniedError(400, "llaves", _("La llave pública no es válida."))
    token = secrets.token_urlsafe(16)  # 128 bits
    with transaction.atomic():
        _writable_latest(record, body.key_id)
        try:
            with transaction.atomic():
                link = RemoteLink.objects.create(
                    organization=_org(request),
                    uid=body.uid,
                    record=record,
                    template_version=version,
                    author_id=request.user.pk,
                    token_hash=hash_token(token),
                    record_key_id=body.key_id,
                    public_key=public_key,
                    expires_at=timezone.now() + timedelta(days=body.dias),
                    appointment_uid=appointment_uid,
                )
        except IntegrityError as exc:
            raise DeniedError(409, "link", _("Ese link ya existe.")) from exc
        audit(action, request=request, obj=record, data={"link": str(link.uid), **data})
    url_path = f"/{path}/{token}"
    url = f"{settings.PUBLIC_URL}{url_path}" if settings.PUBLIC_URL else request.build_absolute_uri(url_path)
    return link, {"token": token, "url": url, "solo_red_local": only_local(url)}


def only_local(url: str) -> bool:
    """Si el host del link solo existe dentro de una red privada: IP no global (incluye
    100.64/10 de Tailscale), localhost, nombre sin punto o dominio reservado para redes locales."""
    host = urlsplit(url).hostname or ""
    try:
        return not ipaddress.ip_address(host).is_global
    except ValueError:
        return "." not in host or host.endswith((".local", ".lan", ".internal", ".home.arpa"))


@records_router.get("/{uid}/pruebas/links")
@requires("pruebas.aplicar")
def list_links(request: HttpRequest, uid: uuid.UUID) -> dict[str, Any]:
    """Si puedo mandar links y los que aún se pueden contestar (los usados ya están en el historial)."""
    record, _latest = _access(request, uid)
    pending = pending_links(record, Template.Kind.PRUEBA)
    return {
        "activa": "remota" not in disabled_for(request.membership),  # type: ignore[attr-defined]
        "links": [
            _link_out(x) for x in pending.select_related("template_version__template").order_by("created_at")
        ],
    }


@records_router.delete("/{uid}/pruebas/links/{link_uid}")
@requires("pruebas.aplicar")
def revoke_link(request: HttpRequest, uid: uuid.UUID, link_uid: uuid.UUID) -> dict[str, Any]:
    record, _latest = _access(request, uid)
    delete_link(request, record, link_uid, Template.Kind.PRUEBA, "pruebas.link_revocar")
    return {}


def pending_links(record: Record, kind: str) -> QuerySet[RemoteLink]:
    """Los que aún se pueden contestar (los usados ya están en el expediente)."""
    return RemoteLink.objects.filter(
        record=record,
        template_version__template__kind=kind,
        used_at__isnull=True,
        expires_at__gt=timezone.now(),
    )


def delete_link(request: HttpRequest, record: Record, link_uid: uuid.UUID, kind: str, action: str) -> None:
    """Solo uno sin usar: lo ya contestado es parte del expediente."""
    found = RemoteLink.objects.filter(
        record=record, uid=link_uid, template_version__template__kind=kind, used_at__isnull=True
    )
    if not found.delete()[0]:
        raise Http404
    audit(action, request=request, obj=record, data={"link": str(link_uid)})


class _PerIp(SimpleRateThrottle):
    """Intentos por IP (la de apps.audit, que sabe de proxies de confianza)."""

    scope = "pruebas_remotas"

    def get_cache_key(self, request: HttpRequest) -> str:
        return self.cache_format % {"scope": self.scope, "ident": client_ip(request)}


THROTTLE = _PerIp("30/h")


def gone() -> DeniedError:
    # Un solo mensaje para usado, caducado, revocado o inexistente: no dice cuál.
    return DeniedError(
        410, "link_no_disponible", _("Este link ya no está disponible. Pide uno nuevo a tu terapeuta.")
    )


def sealed_key_id(link: RemoteLink) -> str:
    return f"{link.record_key_id}:remota:{link.uid.hex}"  # = client.remote_key_id


# El interruptor que apaga cada clase de link (apps/assessments/services.py FUNCTIONS).
SWITCH: dict[str, str] = {
    Template.Kind.PRUEBA: "remota",
    Template.Kind.CONSENTIMIENTO: "consentimiento_remoto",
}


def usable(token: str, kind: str) -> RemoteLink:
    """El link vigente de esa clase: un token de prueba no sirve en /api/c ni al revés."""
    link: RemoteLink | None = (
        RemoteLink.unscoped.filter(
            token_hash=hash_token(token),
            template_version__template__kind=kind,
            used_at__isnull=True,
            expires_at__gt=timezone.now(),
        )
        .select_related("record", "author", "template_version__template")
        .first()
    )
    if link is None:
        raise gone()
    with activate(link.organization_id):  # sin sesión no hay organización activa
        if _hidden(link.record):
            raise gone()
    author = Membership.unscoped.filter(organization_id=link.organization_id, user_id=link.author_id).first()
    if author is None or {link.template_version.template.key, SWITCH[kind]} & disabled_for(author):
        raise gone()
    latest = crypto_services.latest_record_key(link.record.uid)
    # Si la llave rotó, alguien perdió acceso: lo nuevo no debe poder leerlo con la vieja.
    if latest is None or latest.rotation_needed or latest.key_id != link.record_key_id:
        raise gone()
    return link


def sealed_for(link: RemoteLink, sobre: str) -> bytes:
    """El sobre, si es una sealed box a la pública de este link."""
    data = _decode(sobre)
    try:
        parsed = env.parse(data)
    except CryptoError as exc:
        raise DeniedError(400, "llaves", _("El sobre no es válido.")) from exc
    if parsed.alg != env.ALG_SEALED or parsed.key_id != sealed_key_id(link):
        raise DeniedError(400, "llaves", _("El sobre no es válido."))
    return data


def spend(link: RemoteLink) -> None:
    """Gasta el link; va dentro de la transacción que guarda lo que mandó el paciente."""
    try:
        _writable_latest(link.record, link.record_key_id)
    except DeniedError as exc:
        raise gone() from exc
    # El UPDATE condicionado es el candado: solo uno de dos envíos simultáneos lo gana.
    if not RemoteLink.unscoped.filter(pk=link.pk, used_at__isnull=True).update(used_at=timezone.now()):
        raise gone()


@public_router.get("/{token}", throttle=THROTTLE)
@public
def remote_page(request: HttpRequest, token: str) -> dict[str, Any]:
    """Lo que necesita el navegador del paciente: la prueba y la pública del link."""
    link = usable(token, Template.Kind.PRUEBA)
    audit("pruebas.link_abrir", organization_id=link.organization_id, obj=link.record, request=request)
    return {
        "expediente": link.record.uid,
        "prueba": link.template_version.template_id,
        "version_prueba": link.template_version.version,
        "definicion": link.template_version.definition,
        "llave_publica": b64e(bytes(link.public_key)),
        "key_id": sealed_key_id(link),
        "caduca": link.expires_at,
    }


@public_router.post("/{token}", throttle=THROTTLE)
@public
def remote_answer(request: HttpRequest, token: str, body: RemoteIn) -> dict[str, Any]:
    """Guarda el resultado y gasta el link en la misma transacción: de dos envíos, uno gana."""
    link = usable(token, Template.Kind.PRUEBA)
    data = sealed_for(link, body.sobre)
    with transaction.atomic():
        spend(link)
        try:
            with transaction.atomic():
                Result.unscoped.create(
                    organization_id=link.organization_id,
                    uid=body.uid,
                    record=link.record,
                    template_version=link.template_version,
                    env=data,
                    has_alert=body.con_alerta,
                    origin=Result.Origin.REMOTA,
                    author_id=link.author_id,
                    appointment_uid=link.appointment_uid,
                )
        except IntegrityError as exc:
            raise DeniedError(409, "resultado", _("Ese resultado ya existe.")) from exc
        audit(
            "pruebas.remota",
            request=request,
            organization_id=link.organization_id,
            obj=link.record,
            data={"resultado": str(body.uid), "link": str(link.uid)},
        )
    _complete(request, link.organization_id, link.appointment_uid)
    return {}


@records_router.post("/{uid}/pruebas/{result_uid}")
@requires("pruebas.aplicar")
def apply(request: HttpRequest, uid: uuid.UUID, result_uid: uuid.UUID, body: ResultIn) -> dict[str, Any]:
    """Resultado de una aplicación en sesión. No hay borrador: se guarda una vez y no cambia."""
    record, _latest = _access(request, uid)
    data = _decode(body.sobre)
    key_id = _envelope_key_id(data)
    version = (
        TemplateVersion.objects.filter(
            template__in=_visible(request), template_id=body.prueba, version=body.version_prueba
        )
        .select_related("template")
        .first()
    )
    if version is None:
        raise DeniedError(400, "prueba", _("Esa versión de prueba no existe."))
    if version.template.key in disabled_for(request.membership):  # type: ignore[attr-defined]
        raise DeniedError(409, "desactivada", _("Esta prueba está desactivada."))
    # Solo un adjunto suelto: uno de nota (fase 9a) es de esa nota.
    loose = Attachment.objects.filter(uid=body.adjunto, record=record, note=None, addendum=None)
    if body.adjunto is not None and not loose.exists():
        raise DeniedError(400, "adjunto", _("Ese archivo no es de este expediente."))
    _check_appointment(record, body.cita)
    with transaction.atomic():
        _writable_latest(record, key_id)
        try:
            with transaction.atomic():
                result = Result.objects.create(
                    organization=_org(request),
                    uid=result_uid,
                    record=record,
                    template_version=version,
                    env=data,
                    has_alert=body.con_alerta,
                    author_id=request.user.pk,
                    origin=Result.Origin.PAPEL if body.adjunto else Result.Origin.SESION,
                    attachment_uid=body.adjunto,
                    appointment_uid=body.cita,
                )
        except IntegrityError as exc:  # el mismo uid: no se reemplaza
            raise DeniedError(409, "resultado", _("Ese resultado ya existe.")) from exc
        audit(
            "pruebas.aplicar",
            request=request,
            obj=record,
            data={
                "resultado": str(result_uid),
                "prueba": version.template.key,
                "version": version.version,
                **({"adjunto": str(body.adjunto)} if body.adjunto else {}),
                **({"cita": str(body.cita)} if body.cita else {}),
            },
        )
    _complete(request, record.organization_id, body.cita)
    return _result_out(result)
