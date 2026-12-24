"""/api/public/v1/<dirección>: la página pública de reserva (fase 10a).

Sin sesión. Solo existe si la organización eligió una dirección (Organization.booking_slug) y
solo ofrece los tipos de cita marcados como reservables. No devuelve nada de pacientes: los
huecos son horas sueltas, sin decir quién ocupa las demás.
"""

import base64
import hashlib
import hmac
import json
import re
from datetime import date, datetime, timedelta
from typing import Annotated, Any
from zoneinfo import ZoneInfo

from altcha.v1 import ChallengeOptions, create_challenge, verify_solution
from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.http import Http404, HttpRequest
from django.utils import timezone
from django.utils.translation import gettext as _
from ninja import Field, Query, Router, Schema, Status

from apps.assessments.api import _PerIp
from apps.audit.services import record
from apps.core_country import get_country_pack
from apps.orgs.models import Membership, Organization
from apps.orgs.permissions import DeniedError, public_api
from apps.scheduling.models import AppointmentType, AvailabilityRule, BookingRequest
from apps.scheduling.services import (
    THERAPIST_ROLES,
    BookingError,
    booking_limit,
    can_change,
    find_by_folio,
    free_slots,
    new_code,
    patient_cancel,
    patient_confirm,
    patient_reschedule,
    request_booking,
)

router = Router(tags=["reservas"])

MAX_DAYS = 31
MAX_YEARS_DAYS = 2 * 366  # huecos de hasta dos años adelante; más allá, fechas absurdas
# Lo que cabe en un entero de la base: un id más grande daría 500 en vez de 404 (Schemathesis).
Id = Annotated[int, Field(ge=1, le=2**31 - 1)]
PHONE = re.compile(r"^[0-9 +()-]{7,20}$")


class _Look(_PerIp):
    scope = "reservas_ver"


class _Ask(_PerIp):
    scope = "reservas_pedir"


class _Folio(_PerIp):
    scope = "reservas_folio"


# 10 solicitudes por hora alcanzan para una familia y frenan a quien llena la agenda de
# solicitudes falsas. 30 usos del folio por hora sobran para quien tiene el suyo y frenan a
# quien prueba folios al azar.
LOOK, ASK, FOLIO = _Look("600/h"), _Ask("10/h"), _Folio("30/h")


class RequestIn(Schema):
    terapeuta: Id
    tipo: Id
    inicio: datetime
    nombres: str
    apellidos: str
    email: str
    telefono: str
    altcha: str = ""  # la solución del reto, si la organización lo pide


def _org(slug: str) -> Organization:
    org = Organization.objects.filter(booking_slug=slug).exclude(booking_slug="").first()
    if org is None:
        raise Http404
    return org


def _therapists(org: Organization) -> Any:
    """Quien atiende y tiene horario: sin horario no habría huecos que ofrecer."""
    with_rules = AvailabilityRule.unscoped.filter(organization=org).values("therapist_id")
    return (
        Membership.unscoped.filter(organization=org, role__in=THERAPIST_ROLES, user_id__in=with_rules)
        .select_related("user")
        .order_by("user__full_name", "user_id")
    )


def _type(org: Organization, type_id: int) -> AppointmentType:
    found = AppointmentType.unscoped.filter(organization=org, pk=type_id, active=True, online_booking=True)
    kind: AppointmentType | None = found.first()
    if kind is None:
        raise Http404
    return kind


def _therapist(org: Organization, therapist_id: int) -> Membership:
    member: Membership | None = _therapists(org).filter(user_id=therapist_id).first()
    if member is None:
        raise Http404
    return member


@router.get("/{slug}", throttle=LOOK)
@public_api
def booking_page(request: HttpRequest, slug: str) -> dict[str, Any]:
    org = _org(slug)
    kinds = AppointmentType.unscoped.filter(organization=org, active=True, online_booking=True)
    return {
        "nombre": org.name,
        "zona_horaria": org.time_zone,
        "cancelacion_horas": org.cancel_min_hours,
        "altcha": org.booking_altcha,
        "reservas_hasta": booking_limit(org, timezone.now()),
        "tipos": [
            {
                "id": t.pk,
                "nombre": t.name,
                "duracion": t.duration_minutes,
                "modalidad": t.modality,
                "precio": f"{t.price:.2f}",
                "moneda": get_country_pack().currency,
            }
            for t in kinds.order_by("name")
        ],
        # Solo el nombre: el email de la cuenta no sale a internet.
        "terapeutas": [
            {"id": m.user_id, "nombre": m.user.full_name or _("Profesionista")} for m in _therapists(org)
        ],
    }


@router.get("/{slug}/huecos", throttle=LOOK)
@public_api
def slots(
    request: HttpRequest,
    slug: str,
    terapeuta: Query[Id],
    tipo: Query[Id],
    desde: date,
    hasta: date,
) -> list[datetime]:
    """Inicios libres en UTC, de `desde` a `hasta` (días en la zona de la organización)."""
    org = _org(slug)
    near = timezone.now().date()
    if not 0 <= (hasta - desde).days < MAX_DAYS or abs((desde - near).days) > MAX_YEARS_DAYS:
        raise DeniedError(400, "rango", _("Pide de 1 a 31 días."))
    member = _therapist(org, terapeuta)
    return free_slots(org, member.user_id, _type(org, tipo), desde, hasta)


# --- ALTCHA (opcional): prueba de trabajo, sin servicios de fuera (regla 7) ---
ALTCHA_TTL = timedelta(minutes=10)
# Unos 50 mil SHA-256 en el navegador: menos de un segundo para una persona, caro para mil solicitudes.
ALTCHA_MAX = 50_000


def _altcha_key() -> str:
    """Derivada de SECRET_KEY, como setup_token: no se guarda en ningún lado."""
    return hmac.new(settings.SECRET_KEY.encode(), b"monali-altcha", hashlib.sha256).hexdigest()


@router.get("/{slug}/reto", throttle=LOOK)
@public_api
def challenge(request: HttpRequest, slug: str) -> dict[str, Any]:
    _org(slug)
    options = ChallengeOptions(
        hmac_key=_altcha_key(), max_number=ALTCHA_MAX, expires=timezone.now() + ALTCHA_TTL
    )
    return dict(create_challenge(options).to_dict())


def _check_altcha(payload: str) -> None:
    """Una solución vale una vez: su firma se recuerda hasta que el reto caduca."""
    try:
        ok, _error = verify_solution(payload, _altcha_key(), check_expires=True)
        # El reto, no el payload: el mismo reto re-codificado tampoco pasa dos veces.
        used = str(json.loads(base64.b64decode(payload))["challenge"]) if ok else ""
    except Exception:  # payload mal formado: base64 o JSON roto
        ok, used = False, ""
    if not ok or not cache.add(f"altcha:{used}", 1, timeout=int(ALTCHA_TTL.total_seconds())):
        raise DeniedError(400, "altcha", _("No pudimos comprobar que no eres un robot. Intenta de nuevo."))


def _start(org: Organization, start: datetime) -> datetime:
    """Sin zona, la de la organización. Fuera de ±2 años, ni se busca: no es un hueco."""
    start = start if start.tzinfo else start.replace(tzinfo=ZoneInfo(org.time_zone))
    if abs((start.date() - timezone.now().date()).days) > MAX_YEARS_DAYS:
        raise DeniedError(409, "hueco", _("Ese horario ya no está disponible. Elige otro."))
    return start


def _clean(body: RequestIn) -> dict[str, str]:
    contact = {
        "nombres": body.nombres.strip(),
        "apellidos": body.apellidos.strip(),
        "email": body.email.strip(),
        "telefono": body.telefono.strip(),
    }
    try:
        validate_email(contact["email"])
    except ValidationError as exc:
        raise DeniedError(400, "email", _("Revisa tu correo electrónico.")) from exc
    if not PHONE.match(contact["telefono"]):
        raise DeniedError(400, "telefono", _("Revisa tu teléfono: de 7 a 20 dígitos."))
    if not contact["nombres"] or not contact["apellidos"] or max(map(len, contact.values())) > 100:
        raise DeniedError(400, "nombre", _("Escribe tu nombre y apellidos."))
    return contact


@router.post("/{slug}/solicitudes", response={201: dict[str, Any]}, throttle=ASK)
@public_api
def ask(request: HttpRequest, slug: str, body: RequestIn) -> Status[dict[str, Any]]:
    """Queda pendiente hasta que la agenda la aprueba. El contacto va cifrado y no a la bitácora."""
    org = _org(slug)
    if org.booking_altcha:
        _check_altcha(body.altcha)
    contact = _clean(body)
    member = _therapist(org, body.terapeuta)
    kind = _type(org, body.tipo)
    start = _start(org, body.inicio)
    code = new_code()
    try:
        req = request_booking(org, member.user, kind, start, contact, code=code)
    except BookingError as exc:
        raise DeniedError(409, "hueco", _("Ese horario ya no está disponible. Elige otro.")) from exc
    record(
        "agenda.solicitud",
        request=request,
        organization_id=org.pk,
        obj=req,
        data={"terapeuta": member.user_id, "tipo": kind.pk},
    )
    # El código sale solo aquí: se guarda su hash.
    return Status(201, {"inicio": req.start, "fin": req.end, "folio": req.folio, "codigo": code})


# --- Con folio y código (fase 10b) ---
# POST con el código en el cuerpo: en la URL quedaría en los logs del proxy.


class CodeIn(Schema):
    codigo: str


class MoveIn(CodeIn):
    inicio: datetime


ERRORS = {
    "solicitud": _("Esta cita ya no se puede cambiar. Llama al consultorio."),
    "politica": _("Ya es muy tarde para cancelar o cambiar en línea. Llama al consultorio."),
    "hueco": _("Ese horario ya no está disponible. Elige otro."),
}


def _find(request: HttpRequest, slug: str, folio: str, code: str) -> BookingRequest:
    org = _org(slug)
    try:
        req = find_by_folio(org, folio, code)
    except BookingError as exc:
        record("agenda.folio_fallido", request=request, organization_id=org.pk, data={"folio": folio[:8]})
        raise DeniedError(
            404, "folio", _("No encontramos esa cita. Revisa el folio y el código, o llama al consultorio.")
        ) from exc
    req.organization = org
    return req


def _view(req: BookingRequest) -> dict[str, Any]:
    appt = req.appointment
    status = req.status
    if status == BookingRequest.Status.APROBADA and appt is not None and appt.status != "confirmada":
        status = appt.status  # cancelada, completada, no_asistio
    start, end = (appt.start, appt.end) if appt else (req.start, req.end)
    return {
        "folio": req.folio,
        "estado": status,
        "tipo": req.type.name,
        "terapeuta": req.therapist.full_name or _("Profesionista"),
        "terapeuta_id": req.therapist_id,
        "tipo_id": req.type_id,
        "inicio": start,
        "fin": end,
        "confirmada": bool(appt and appt.patient_confirmed_at),
        "se_puede_cambiar": can_change(req),
        "cancelacion_horas": req.organization.cancel_min_hours,
    }


def _act(request: HttpRequest, req: BookingRequest, action: str, fn: Any, *args: Any) -> dict[str, Any]:
    try:
        fn(req, *args)
    except BookingError as exc:
        raise DeniedError(409, exc.code, ERRORS.get(exc.code, ERRORS["solicitud"])) from exc
    record(f"agenda.paciente_{action}", request=request, organization_id=req.organization_id, obj=req)
    req.refresh_from_db()
    if req.appointment:
        req.appointment.refresh_from_db()
    return _view(req)


@router.post("/{slug}/citas/{folio}", throttle=FOLIO)
@public_api
def my_booking(request: HttpRequest, slug: str, folio: str, body: CodeIn) -> dict[str, Any]:
    req = _find(request, slug, folio, body.codigo)
    record("agenda.paciente_ver", request=request, organization_id=req.organization_id, obj=req)
    return _view(req)


@router.post("/{slug}/citas/{folio}/confirmar", throttle=FOLIO)
@public_api
def confirm(request: HttpRequest, slug: str, folio: str, body: CodeIn) -> dict[str, Any]:
    return _act(request, _find(request, slug, folio, body.codigo), "confirmar", patient_confirm)


@router.post("/{slug}/citas/{folio}/cancelar", throttle=FOLIO)
@public_api
def cancel(request: HttpRequest, slug: str, folio: str, body: CodeIn) -> dict[str, Any]:
    return _act(request, _find(request, slug, folio, body.codigo), "cancelar", patient_cancel)


@router.post("/{slug}/citas/{folio}/reprogramar", throttle=FOLIO)
@public_api
def reschedule(request: HttpRequest, slug: str, folio: str, body: MoveIn) -> dict[str, Any]:
    req = _find(request, slug, folio, body.codigo)
    start = _start(req.organization, body.inicio)
    return _act(request, req, "reprogramar", patient_reschedule, start)
