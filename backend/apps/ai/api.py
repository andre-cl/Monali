"""Configuración de la IA (solo admin), prueba de conexión (fase 13a) y funciones sobre un
expediente (fase 13c)."""

import re
import uuid
from typing import Any, Literal
from urllib.parse import urlsplit

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.utils.translation import gettext as _
from ninja import Field, Router, Schema

from apps.ai import deid, services
from apps.ai.prompts import INSTRUCCIONES, wrap
from apps.ai.providers import AiError, Provider, chat, models
from apps.ai.providers import transcribe as transcribe_audio
from apps.audit.services import record as audit
from apps.core_country import get_country_pack
from apps.orgs.models import Membership, Organization
from apps.orgs.permissions import DeniedError, requires
from apps.patients.services import full_name
from apps.records.api import _access
from apps.records.models import Consent, Record, RecordPatient

router = Router(tags=["ia"])


class ConfigIn(Schema):
    activo: bool
    proveedor: str
    base_url: str = ""
    modelo: str = ""
    llave: str = ""
    transcripcion_url: str = ""
    transcripcion_modelo: str = ""
    transcripcion_llave: str = ""


def _org(request: HttpRequest) -> Organization:
    org: Organization = request.membership.organization  # type: ignore[attr-defined]
    return org


@router.get("")
@requires("ia.configurar")
def get_config(request: HttpRequest) -> dict[str, Any]:
    return services.public_view(_org(request))


@router.put("")
@requires("ia.configurar")
def save_config(request: HttpRequest, body: ConfigIn) -> dict[str, Any]:
    org = _org(request)
    try:
        services.save(
            org,
            body.activo,
            body.proveedor,
            body.base_url,
            body.modelo,
            body.llave,
            body.transcripcion_url,
            body.transcripcion_modelo,
            body.transcripcion_llave,
        )
    except AiError as exc:
        raise DeniedError(422, "configuracion", str(exc)) from exc
    view = services.public_view(org)
    audit(
        "ia.configurar",
        request=request,
        data={"proveedor": body.proveedor, "activo": body.activo, "local": view["local"]},
    )
    return view


@router.post("/prueba")
@requires("ia.configurar")
def test_connection(request: HttpRequest) -> dict[str, list[str]]:
    try:
        found = models(services.provider(_org(request)))
    except AiError as exc:
        audit("ia.prueba", request=request, data={"ok": False})
        raise DeniedError(422, "ia", str(exc)) from exc
    audit("ia.prueba", request=request, data={"ok": True})
    return {"modelos": found[:50]}


# --- Funciones sobre un expediente (fase 13c) ---------------------------------------
# El navegador descifra y arma el texto; aquí se desidentifica, el terapeuta ve la vista previa y,
# al confirmar, se consulta. Ni el texto, ni el mapa, ni la respuesta se guardan ni van a la bitácora.

MAX_TEXTO = 100_000  # caracteres; el navegador recorta antes a ~60 000


class DeidIn(Schema):
    texto: str = Field(max_length=MAX_TEXTO)
    nombres: list[str] = Field(default_factory=list, max_length=200)


Funcion = Literal["tldr", "historial", "pregunta", "temas", "resumen"]


class ConsultaIn(Schema):
    funcion: Funcion
    texto: str = Field(max_length=MAX_TEXTO)
    # En E2E el terapeuta aceptó que el texto (ya enmascarado por el navegador) pase por el servidor.
    advertencia_aceptada: bool = False


class UsoIn(Schema):
    funcion: Funcion


def _e2e(org: Organization) -> bool:
    return org.encryption == Organization.Encryption.E2E


def _direct(org: Organization, kind: str, base_url: str, model: str, has_key: bool) -> dict[str, str] | None:
    """En E2E, si el navegador puede hablar directo con el proveedor: compatible con OpenAI, sin
    llave (nunca sale del servidor) y con su origen en MONALI_IA_NAVEGADOR (connect-src de la CSP).
    Sirve para el chat y para la transcripción (13e)."""
    if not (_e2e(org) and kind == "openai" and not has_key):
        return None
    parts = urlsplit(base_url)
    if f"{parts.scheme}://{parts.netloc}" not in settings.IA_NAVEGADOR:
        return None
    return {"base_url": base_url, "modelo": model}


@router.get("/estado")
@requires("ia.usar")
def status(request: HttpRequest) -> dict[str, Any]:
    """Si la interfaz muestra la pestaña de IA y, en E2E, si puede llamar directo al proveedor."""
    org = _org(request)
    view = services.public_view(org)
    return {
        "disponible": view["activo"],
        "modo": org.encryption,
        "directo": _direct(org, view["proveedor"], view["base_url"], view["modelo"], view["llave_guardada"]),
    }


def _ready(request: HttpRequest, uid: uuid.UUID, *, plain_text: bool = False) -> tuple[Record, Provider]:
    """Expediente con llave entregada, consentimiento vigente e IA encendida. `plain_text`: la
    ruta recibe texto sin enmascarar, así que en E2E no se permite (lo hace el navegador)."""
    record, _latest = _access(request, uid)
    org = _org(request)
    if plain_text and _e2e(org):
        message = _("En el modo de extremo a extremo el servidor no recibe texto sin enmascarar.")
        raise DeniedError(422, "ia_e2e", str(message))
    if not Consent.current(record, Consent.Kind.USO_IA):
        raise DeniedError(
            403,
            "sin_consentimiento",
            str(_("El paciente no ha firmado el consentimiento de uso de IA o lo revocó.")),
        )
    try:
        return record, services.provider(org)
    except AiError as exc:
        raise DeniedError(422, "ia", str(exc)) from exc


def _patient_names(record: Record) -> list[str]:
    """Los nombres de los pacientes los pone el servidor: no depende de que el navegador los mande."""
    links = RecordPatient.objects.filter(record=record).select_related("patient")
    return [full_name(link.patient) for link in links]


@router.get("/expedientes/{uid}/reglas")
@requires("ia.usar")
def rules(request: HttpRequest, uid: uuid.UUID) -> dict[str, Any]:
    """Lo que el navegador necesita para desidentificar él mismo en E2E (13d)."""
    record, _provider = _ready(request, uid)
    audit("ia.desidentificar", request=request, obj=record, data={"expediente": str(uid), "en": "navegador"})
    return {
        "patrones": dict(get_country_pack().deid_patterns),
        "nombres": _patient_names(record),
        "instrucciones": INSTRUCCIONES,
    }


@router.post("/expedientes/{uid}/uso", response={204: None})
@requires("ia.usar")
def direct_use(request: HttpRequest, uid: uuid.UUID, body: UsoIn) -> HttpResponse:
    """El navegador va a llamar directo al proveedor local: aquí solo queda en la bitácora."""
    record, provider = _ready(request, uid)
    data = {"expediente": str(uid), "funcion": body.funcion, "local": services.is_local(provider.base_url)}
    audit("ia.consultar", request=request, obj=record, data={**data, "directo": True})
    return HttpResponse(status=204)


@router.post("/expedientes/{uid}/desidentificar")
@requires("ia.usar")
def deidentify(request: HttpRequest, uid: uuid.UUID, body: DeidIn) -> dict[str, Any]:
    record, _provider = _ready(request, uid, plain_text=True)
    names = [*body.nombres, *_patient_names(record)]
    texto, mapa = deid.deidentify(body.texto, names)
    audit("ia.desidentificar", request=request, obj=record, data={"expediente": str(uid)})
    return {"texto": texto, "mapa": mapa}


@router.post("/expedientes/{uid}/consultar")
@requires("ia.usar")
def consult(request: HttpRequest, uid: uuid.UUID, body: ConsultaIn) -> dict[str, str]:
    """`texto` ya viene desidentificado y confirmado en la vista previa. Sin herramientas: solo responde."""
    record, provider = _ready(request, uid)
    if _e2e(_org(request)) and not body.advertencia_aceptada:
        raise DeniedError(
            422,
            "advertencia",
            str(_("Confirma que el texto enmascarado pasará por el servidor antes de enviarlo.")),
        )
    data = {"expediente": str(uid), "funcion": body.funcion, "local": services.is_local(provider.base_url)}
    try:
        respuesta = chat(provider, INSTRUCCIONES[body.funcion], wrap(body.texto))
    except AiError as exc:
        audit("ia.consultar", request=request, obj=record, data={**data, "ok": False})
        raise DeniedError(422, "ia", str(exc)) from exc
    audit("ia.consultar", request=request, obj=record, data=data)
    return {"respuesta": respuesta}


# --- Transcripción de sesiones (fase 13e) -------------------------------------------
# El audio llega crudo en el cuerpo y se lee a memoria con request.read(): un multipart de más de
# 2.5 MB Django lo escribiría en /tmp. Se manda al servicio y se descarta: ni disco ni base.

_AUDIO_TYPE = re.compile(r"^audio/[\w.+-]+$")


def _recording_ready(request: HttpRequest, uid: uuid.UUID) -> tuple[Record, Provider]:
    """Expediente con llave entregada, consentimiento de GRABACIÓN vigente y transcripción configurada."""
    record, _latest = _access(request, uid)
    if not Consent.current(record, Consent.Kind.GRABACION):
        raise DeniedError(
            403,
            "sin_consentimiento",
            str(_("El paciente no ha firmado el consentimiento de grabación o lo revocó.")),
        )
    try:
        return record, services.stt_provider(_org(request))
    except AiError as exc:
        raise DeniedError(422, "ia", str(exc)) from exc


def _no_audio_in_e2e() -> DeniedError:
    message = _(
        "En el modo de extremo a extremo el audio sale del navegador: configura un servicio de "
        "transcripción local, sin llave, en MONALI_IA_NAVEGADOR."
    )
    return DeniedError(422, "ia_e2e", str(message))


@router.get("/expedientes/{uid}/transcripcion")
@requires("ia.usar")
def transcription_status(request: HttpRequest, uid: uuid.UUID) -> dict[str, Any]:
    """Si se puede grabar en este expediente, si el servicio es local y, en E2E, la ruta directa."""
    _record, provider = _recording_ready(request, uid)
    org = _org(request)
    directo = _direct(org, provider.kind, provider.base_url, provider.model, bool(provider.key))
    if _e2e(org) and directo is None:
        raise _no_audio_in_e2e()
    guardar = request.membership.guardar_audio  # type: ignore[attr-defined]
    return {"local": services.is_local(provider.base_url), "directo": directo, "guardar_audio": guardar}


class AudioIn(Schema):
    guardar: bool


@router.get("/mi-audio")
@requires("ia.usar")
def my_audio(request: HttpRequest) -> dict[str, bool]:
    """Si quien transcribe guarda el audio como adjunto de la nota (fase 13f)."""
    return {"guardar": request.membership.guardar_audio}  # type: ignore[attr-defined]


@router.put("/mi-audio")
@requires("ia.usar")
def set_my_audio(request: HttpRequest, body: AudioIn) -> dict[str, bool]:
    member: Membership = request.membership  # type: ignore[attr-defined]
    Membership.objects.filter(pk=member.pk).update(guardar_audio=body.guardar)
    audit("ia.audio", request=request, data={"guardar": body.guardar})
    return {"guardar": body.guardar}


@router.post("/expedientes/{uid}/transcripcion/uso", response={204: None})
@requires("ia.usar")
def transcription_use(request: HttpRequest, uid: uuid.UUID) -> HttpResponse:
    """E2E: el navegador va a mandar el audio directo al servicio local; aquí solo queda en la bitácora."""
    record, provider = _recording_ready(request, uid)
    data = {"expediente": str(uid), "local": services.is_local(provider.base_url), "directo": True}
    audit("ia.transcribir", request=request, obj=record, data=data)
    return HttpResponse(status=204)


@router.post("/expedientes/{uid}/transcribir")
@requires("ia.usar")
def transcribe(request: HttpRequest, uid: uuid.UUID, confirmado: bool = False) -> dict[str, str]:
    """Cuerpo: el audio, crudo. `confirmado`: el terapeuta confirmó el envío (y, si el servicio
    está en la nube, aceptó la advertencia). Devuelve el texto; el navegador lo cifra en la nota."""
    record, provider = _recording_ready(request, uid)
    if _e2e(_org(request)):
        raise _no_audio_in_e2e()
    if not confirmado:
        raise DeniedError(422, "confirmacion", str(_("Confirma el envío del audio antes de transcribir.")))
    limit = settings.TRANSCRIPCION_MAX_MB * 1024 * 1024
    audio = request.read(limit + 1)
    too_big = _("El audio pasa de %(mb)s MB.") % {"mb": settings.TRANSCRIPCION_MAX_MB}
    if len(audio) > limit:
        raise DeniedError(413, "tamano", str(too_big))
    if not audio:
        raise DeniedError(422, "audio", str(_("No llegó audio.")))
    content_type = request.content_type or ""
    data = {"expediente": str(uid), "local": services.is_local(provider.base_url), "bytes": len(audio)}
    try:
        texto = transcribe_audio(
            provider, audio, content_type if _AUDIO_TYPE.match(content_type) else "application/octet-stream"
        )
    except AiError as exc:
        audit("ia.transcribir", request=request, obj=record, data={**data, "ok": False})
        raise DeniedError(422, "ia", str(exc)) from exc
    audit("ia.transcribir", request=request, obj=record, data=data)
    return {"texto": texto}
