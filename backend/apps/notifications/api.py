"""Canales de aviso (solo admin) y la invitación de Telegram para un paciente."""

from typing import Any

from django.http import Http404, HttpRequest
from ninja import Router, Schema

from apps.audit.services import record
from apps.notifications import services
from apps.notifications.channels import CHANNELS, ChannelError
from apps.notifications.models import ChannelConfig, Delivery
from apps.notifications.templates import EVENTOS
from apps.orgs.models import Organization
from apps.orgs.permissions import DeniedError, requires
from apps.patients.api import _get as get_patient

router = Router(tags=["avisos"])


class ConfigIn(Schema):
    activo: bool
    valores: dict[str, str] = {}  # noqa: RUF012


class MensajeIn(Schema):
    asunto: str = ""
    cuerpo: str = ""


class TestIn(Schema):
    destino: str = ""


def _org(request: HttpRequest) -> Organization:
    org: Organization = request.membership.organization  # type: ignore[attr-defined]
    return org


def _kind(kind: str) -> str:
    if kind not in CHANNELS:
        raise Http404
    return kind


@router.get("")
@requires("avisos.configurar")
def list_channels(request: HttpRequest) -> list[dict[str, Any]]:
    return [services.public_view(_org(request), kind) for kind in CHANNELS]


@router.get("/activos")
@requires("pacientes.ver")
def active_channels(request: HttpRequest) -> list[str]:
    """Solo qué canales están activos, sin su configuración: la ficha del paciente lo usa."""
    return list(
        ChannelConfig.unscoped.filter(organization=_org(request), enabled=True).values_list("kind", flat=True)
    )


@router.get("/entregas")
@requires("avisos.configurar")
def list_deliveries(request: HttpRequest) -> list[dict[str, Any]]:
    """Registro de avisos automáticos. Nunca el texto ni el destino: esos no se guardan.
    shortcut: solo las últimas 100 entregas, sin paginar; paginar cuando el registro crezca."""
    rows = Delivery.unscoped.filter(organization=_org(request)).order_by("-id")[:100]
    return [
        {
            "evento": r.evento,
            "estado": r.estado,
            "canal": r.canal,
            "error": r.error,
            "creado": r.created_at.isoformat(),
            "enviado": r.sent_at.isoformat() if r.sent_at else None,
        }
        for r in rows
    ]


@router.get("/mensajes")
@requires("avisos.configurar")
def list_messages(request: HttpRequest) -> list[dict[str, str]]:
    return services.mensajes(_org(request))


@router.put("/mensajes/{evento}")
@requires("avisos.configurar")
def save_message(request: HttpRequest, evento: str, body: MensajeIn) -> dict[str, str]:
    if evento not in EVENTOS:
        raise Http404
    try:
        out = services.guardar_mensaje(_org(request), evento, body.asunto, body.cuerpo)
    except ChannelError as exc:
        raise DeniedError(422, "mensaje", str(exc)) from exc
    record("avisos.mensaje", request=request, data={"evento": evento})  # sin el texto
    return out


@router.put("/{kind}")
@requires("avisos.configurar")
def save_channel(request: HttpRequest, kind: str, body: ConfigIn) -> dict[str, Any]:
    org = _org(request)
    try:
        services.save(org, _kind(kind), body.activo, body.valores)
    except ChannelError as exc:
        raise DeniedError(422, "configuracion", str(exc)) from exc
    record("avisos.configurar", request=request, data={"canal": kind, "activo": body.activo})
    return services.public_view(org, kind)


@router.post("/{kind}/prueba")
@requires("avisos.configurar")
def test_channel(request: HttpRequest, kind: str, body: TestIn) -> dict[str, str]:
    try:
        out = services.send_test(_org(request), _kind(kind), body.destino)
    except ChannelError as exc:
        record("avisos.prueba", request=request, data={"canal": kind, "ok": False})
        raise DeniedError(422, "canal", str(exc)) from exc
    record("avisos.prueba", request=request, data={"canal": kind, "ok": True})
    return out


@router.post("/pacientes/{patient_id}/telegram")
@requires("pacientes.editar")
def invite_telegram(request: HttpRequest, patient_id: int) -> dict[str, str]:
    patient = get_patient(request, patient_id)
    try:
        link = services.telegram_invite(patient)
    except ChannelError as exc:
        raise DeniedError(422, "canal", str(exc)) from exc
    record("pacientes.telegram_invitar", request=request, obj=patient)
    return {"link": link}
