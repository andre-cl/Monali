"""/api/agenda: tipos de cita, disponibilidad, citas y ocupación de salas.

Admin y recepcionista ven y agendan a cualquiera; el terapeuta, solo lo suyo (y de los
demás, solo qué salas están ocupadas). Supervisor y auditor no ven agenda.
"""

import re
import secrets
import uuid
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any, Literal
from zoneinfo import ZoneInfo

from django.db import IntegrityError, transaction
from django.db.models import Max
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.translation import gettext as _
from ninja import Router, Schema
from pydantic import Field

from apps.assessments.models import Result
from apps.audit.services import record
from apps.core_country import get_country_pack
from apps.orgs.models import Membership, Organization, Role, Room
from apps.orgs.permissions import DeniedError, can, public, requires
from apps.orgs.services import hash_token
from apps.patients.api import _get as get_patient
from apps.patients.services import get_data
from apps.records.api import my_record_ids
from apps.records.models import Note, RecordPatient
from apps.records.notes import attention
from apps.scheduling import ical
from apps.scheduling.models import (
    Appointment,
    AppointmentSeries,
    AppointmentType,
    AvailabilityException,
    AvailabilityRule,
    BookingNotice,
    BookingRequest,
    Payment,
)
from apps.scheduling.services import (
    THERAPIST_ROLES,
    BookingError,
    SeriesError,
    approve,
    book,
    book_series,
    cancel_series,
    change,
    get_contact,
    notice_name,
    reject,
)
from apps.templates_engine.models import Template, TemplateVersion

router = Router(tags=["agenda"])
today_router = Router(tags=["agenda"])

MAX_RANGE = timedelta(days=62)
COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")
MESSAGES = {
    "terapeuta_invalido": _("Esa persona no atiende citas en esta organización."),
    "sala": _("Las citas presenciales llevan sala; las en línea, no."),
    "fuera_de_horario": _("Está fuera del horario del terapeuta. Agrega un horario extra si hace falta."),
    "consultorio": _("La sala ya está ocupada a esa hora."),
    "terapeuta": _("El terapeuta ya tiene una cita a esa hora."),
    "descanso": _("No respeta el descanso entre citas del terapeuta."),
    "completada": _("La cita ya se completó: no se puede mover ni cancelar."),
    "solicitud": _("Esa solicitud ya se aprobó o se rechazó."),
    "hueco": _("Ese horario ya no está disponible. Elige otro."),
}


class TypeIn(Schema):
    nombre: str
    duracion: int
    precio: Decimal
    color: str
    modalidad: AppointmentType.Modality = AppointmentType.Modality.PRESENCIAL
    prueba: int | None = None
    reservable: bool = False  # se ofrece en la página pública de reserva


class TypePatch(Schema):
    nombre: str | None = None
    duracion: int | None = None
    precio: Decimal | None = None
    color: str | None = None
    activo: bool | None = None
    modalidad: AppointmentType.Modality | None = None
    prueba: int | None = None  # null la quita; si no viene, no cambia
    reservable: bool | None = None


class RuleIn(Schema):
    dia: int
    desde: time
    hasta: time


class AvailabilityIn(Schema):
    reglas: list[RuleIn]
    descanso: int = 0
    festivos: bool = True


class ExceptionIn(Schema):
    desde: datetime
    hasta: datetime
    tipo: AvailabilityException.Kind


class AppointmentIn(Schema):
    terapeuta: int
    paciente: int
    tipo: int
    sala: int | None = None
    inicio: datetime
    estado: Appointment.Status = Appointment.Status.SOLICITADA


class ApproveIn(Schema):
    paciente: int
    sala: int | None = None


class AppointmentPatch(Schema):
    inicio: datetime | None = None
    sala: int | None = None
    estado: Appointment.Status | None = None


# --- Ayudantes ---


def _org(request: HttpRequest) -> Organization:
    org: Organization = request.membership.organization  # type: ignore[attr-defined]
    return org


def _is_therapist(request: HttpRequest) -> bool:
    return request.membership.role == Role.TERAPEUTA  # type: ignore[attr-defined, no-any-return]


def _own_only(request: HttpRequest, therapist_id: int) -> None:
    if _is_therapist(request) and therapist_id != request.user.pk:
        raise DeniedError(403, "propia", _("Solo puedes cambiar tu propia agenda."))


def _aware(request: HttpRequest, value: datetime) -> datetime:
    """Una fecha sin zona se lee en la zona de la organización."""
    return value if value.tzinfo else value.replace(tzinfo=ZoneInfo(_org(request).time_zone))


def _range(request: HttpRequest, desde: date, hasta: date) -> tuple[datetime, datetime]:
    if hasta <= desde or hasta - desde > MAX_RANGE:
        raise DeniedError(400, "rango", _("Pide un rango de hasta 62 días."))
    tz = ZoneInfo(_org(request).time_zone)
    return datetime.combine(desde, time(), tz), datetime.combine(hasta, time(), tz)


def _booking(exc: BookingError) -> DeniedError:
    return DeniedError(409, exc.code, MESSAGES[exc.code])


def _visible() -> Any:
    return Appointment.objects.filter(patient__blocked_at__isnull=True).select_related(
        "patient", "type", "series"
    )


def _out(appt: Appointment) -> dict[str, Any]:
    data = get_data(appt.patient)
    return {
        "uid": appt.uid,
        "terapeuta": appt.therapist_id,
        "paciente": appt.patient_id,
        "paciente_nombre": f"{data.get('nombres', '')} {data.get('apellidos', '')}".strip(),
        "liga": "" if appt.room_id else data.get("liga", ""),  # sin sala = en línea
        "tipo": appt.type_id,
        "sala": appt.room_id,
        "inicio": appt.start.astimezone(UTC),  # siempre UTC, venga de la base o recién creada
        "fin": appt.end.astimezone(UTC),
        "estado": appt.status,
        "serie": appt.series.uid if appt.series else None,
        "confirmo_asistencia": appt.patient_confirmed_at,  # con su folio (fase 10b)
    }


def _type_out(t: AppointmentType) -> dict[str, Any]:
    return {
        "id": t.pk,
        "nombre": t.name,
        "duracion": t.duration_minutes,
        "precio": f"{t.price:.2f}",
        "moneda": get_country_pack().currency,
        "color": t.color,
        "modalidad": t.modality,
        "activo": t.active,
        "prueba": t.assessment_id,
        "reservable": t.online_booking,
    }


def _check_type(t: AppointmentType) -> None:
    ok = t.name.strip() and 5 <= t.duration_minutes <= 480 and t.price >= 0 and COLOR.match(t.color)
    if not ok:
        raise DeniedError(400, "tipo", _("Revisa nombre, duración (5 a 480 min), precio y color (#RRGGBB)."))
    usable = Template.visible_to(t.organization_id, Template.Kind.PRUEBA).filter(archived_at__isnull=True)
    if t.assessment_id is not None and not usable.filter(pk=t.assessment_id).exists():
        raise DeniedError(400, "prueba", _("Esa prueba no existe o está archivada."))


# --- Tipos de cita ---


@router.get("/tipos")
@requires("agenda.ver")
def list_types(request: HttpRequest) -> list[dict[str, Any]]:
    return [_type_out(t) for t in AppointmentType.objects.order_by("name")]


@router.post("/tipos")
@requires("agenda.configurar")
def create_type(request: HttpRequest, body: TypeIn) -> dict[str, Any]:
    t = AppointmentType(
        organization=_org(request),
        name=body.nombre,
        duration_minutes=body.duracion,
        price=body.precio,
        color=body.color,
        modality=body.modalidad,
        assessment_id=body.prueba,
        online_booking=body.reservable,
    )
    _check_type(t)
    t.save()
    record("agenda.tipo_alta", request=request, obj=t)
    return _type_out(t)


@router.patch("/tipos/{type_id}")
@requires("agenda.configurar")
def update_type(request: HttpRequest, type_id: int, body: TypePatch) -> dict[str, Any]:
    t = get_object_or_404(AppointmentType.objects, pk=type_id)
    fields = {
        "nombre": "name",
        "duracion": "duration_minutes",
        "precio": "price",
        "color": "color",
        "activo": "active",
        "modalidad": "modality",
        "reservable": "online_booking",
    }
    for key, value in body.dict(exclude_none=True).items():
        if key != "prueba":
            setattr(t, fields[key], value)
    if "prueba" in body.model_fields_set:
        t.assessment_id = body.prueba
    _check_type(t)
    t.save()
    record("agenda.tipo_editar", request=request, obj=t, data={"campos": sorted(body.model_fields_set)})
    return _type_out(t)


# --- Disponibilidad ---


def _therapist(request: HttpRequest, therapist_id: int) -> Membership:
    member: Membership | None = Membership.objects.filter(
        user_id=therapist_id, role__in=THERAPIST_ROLES
    ).first()
    if member is None:
        raise Http404
    return member


@router.get("/terapeutas")
@requires("agenda.ver")
def list_therapists(request: HttpRequest) -> list[dict[str, Any]]:
    """A quién se le puede agendar (la recepción no ve la lista de miembros). El terapeuta, solo a sí."""
    members = Membership.objects.filter(role__in=THERAPIST_ROLES).select_related("user")
    if _is_therapist(request):
        members = members.filter(user_id=request.user.pk)
    return [
        {"id": m.user_id, "nombre": m.user.full_name or m.user.email}
        for m in members.order_by("user__full_name", "user_id")
    ]


def _availability_out(member: Membership) -> dict[str, Any]:
    rules = AvailabilityRule.objects.filter(therapist_id=member.user_id).order_by("weekday", "start_time")
    exceptions = AvailabilityException.objects.filter(
        therapist_id=member.user_id, end__gte=timezone.now()
    ).order_by("start")
    return {
        "reglas": [{"dia": r.weekday, "desde": r.start_time, "hasta": r.end_time} for r in rules],
        "excepciones": [{"id": e.pk, "desde": e.start, "hasta": e.end, "tipo": e.kind} for e in exceptions],
        "descanso": member.buffer_minutes,
        "festivos": member.works_holidays,
    }


@router.get("/disponibilidad/{therapist_id}")
@requires("agenda.ver")
def get_availability(request: HttpRequest, therapist_id: int) -> dict[str, Any]:
    _own_only(request, therapist_id)
    return _availability_out(_therapist(request, therapist_id))


@router.put("/disponibilidad/{therapist_id}")
@requires("agenda.disponibilidad")
def set_availability(request: HttpRequest, therapist_id: int, body: AvailabilityIn) -> dict[str, Any]:
    """Reemplaza el horario semanal completo y el descanso."""
    _own_only(request, therapist_id)
    member = _therapist(request, therapist_id)
    if any(not 0 <= r.dia <= 6 or r.desde >= r.hasta for r in body.reglas) or not 0 <= body.descanso <= 120:
        raise DeniedError(400, "horario", _("Cada horario necesita día de 0 (lunes) a 6 y desde < hasta."))
    with transaction.atomic():
        AvailabilityRule.objects.filter(therapist_id=therapist_id).delete()
        AvailabilityRule.objects.bulk_create(
            AvailabilityRule(
                organization=_org(request),
                therapist_id=therapist_id,
                weekday=r.dia,
                start_time=r.desde,
                end_time=r.hasta,
            )
            for r in body.reglas
        )
        Membership.objects.filter(pk=member.pk).update(
            buffer_minutes=body.descanso, works_holidays=body.festivos
        )
        member.buffer_minutes, member.works_holidays = body.descanso, body.festivos
    record(
        "agenda.disponibilidad",
        request=request,
        data={"terapeuta": therapist_id, "reglas": len(body.reglas), "festivos": body.festivos},
    )
    return _availability_out(member)


@router.post("/disponibilidad/{therapist_id}/excepciones")
@requires("agenda.disponibilidad")
def add_exception(request: HttpRequest, therapist_id: int, body: ExceptionIn) -> dict[str, Any]:
    _own_only(request, therapist_id)
    _therapist(request, therapist_id)
    start, end = _aware(request, body.desde), _aware(request, body.hasta)
    if end <= start:
        raise DeniedError(400, "horario", _("La excepción debe terminar después de empezar."))
    exc = AvailabilityException.objects.create(
        organization=_org(request), therapist_id=therapist_id, start=start, end=end, kind=body.tipo
    )
    record("agenda.excepcion", request=request, obj=exc, data={"terapeuta": therapist_id, "tipo": body.tipo})
    return {
        "id": exc.pk,
        "desde": exc.start.astimezone(UTC),
        "hasta": exc.end.astimezone(UTC),
        "tipo": exc.kind,
    }


@router.delete("/disponibilidad/{therapist_id}/excepciones/{exception_id}")
@requires("agenda.disponibilidad")
def delete_exception(request: HttpRequest, therapist_id: int, exception_id: int) -> dict[str, Any]:
    _own_only(request, therapist_id)
    exc = get_object_or_404(AvailabilityException.objects, pk=exception_id, therapist_id=therapist_id)
    record("agenda.excepcion_baja", request=request, obj=exc, data={"terapeuta": therapist_id})
    exc.delete()
    return {}


# --- Citas ---


@router.get("/citas")
@requires("agenda.ver")
def list_appointments(
    request: HttpRequest, desde: date, hasta: date, terapeuta: int | None = None
) -> list[dict[str, Any]]:
    start, end = _range(request, desde, hasta)
    appts = _visible().filter(start__lt=end, end__gt=start)
    if _is_therapist(request):
        appts = appts.filter(therapist_id=request.user.pk)
    if terapeuta is not None:
        appts = appts.filter(therapist_id=terapeuta)
    out = [_out(a) for a in appts.order_by("start")]
    record("agenda.listar", request=request, data={"resultados": len(out)})
    return out


@router.post("/citas")
@requires("agenda.editar")
def create_appointment(request: HttpRequest, body: AppointmentIn) -> dict[str, Any]:
    _own_only(request, body.terapeuta)
    patient = get_patient(request, body.paciente)
    kind = get_object_or_404(AppointmentType.objects, pk=body.tipo, active=True)
    room = None if body.sala is None else get_object_or_404(Room.objects, pk=body.sala)
    therapist = Membership.objects.filter(user_id=body.terapeuta).select_related("user").first()
    if therapist is None:
        raise _booking(BookingError("terapeuta_invalido"))
    try:
        appt = book(
            _org(request),
            therapist=therapist.user,
            patient=patient,
            type=kind,
            room=room,
            start=_aware(request, body.inicio),
            created_by=request.user,  # type: ignore[arg-type]
            status=body.estado,
        )
    except BookingError as exc:
        raise _booking(exc) from exc
    record(
        "agenda.alta", request=request, obj=appt, data={"terapeuta": body.terapeuta, "estado": appt.status}
    )
    return _out(appt)


@router.patch("/citas/{uid}")
@requires("agenda.editar")
def update_appointment(request: HttpRequest, uid: uuid.UUID, body: AppointmentPatch) -> dict[str, Any]:
    appt = _visible().filter(uid=uid).first()
    if appt is None or (_is_therapist(request) and appt.therapist_id != request.user.pk):
        raise Http404
    changes = body.dict(exclude_unset=True)
    fields: dict[str, Any] = {}
    if "inicio" in changes and body.inicio is not None:
        fields["start"] = _aware(request, body.inicio)
    if "sala" in changes:
        fields["room"] = None if body.sala is None else get_object_or_404(Room.objects, pk=body.sala)
    if "estado" in changes and body.estado is not None:
        fields["status"] = body.estado
    try:
        change(appt, **fields)
    except BookingError as exc:
        raise _booking(exc) from exc
    record(
        "agenda.editar", request=request, obj=appt, data={"campos": sorted(changes), "estado": appt.status}
    )
    return _out(appt)


# --- Solicitudes de la página pública (fase 10a) ---


def _requests(request: HttpRequest) -> Any:
    found = BookingRequest.objects.all()
    return found.filter(therapist_id=request.user.pk) if _is_therapist(request) else found


@router.get("/solicitudes")
@requires("agenda.ver")
def list_requests(request: HttpRequest) -> list[dict[str, Any]]:
    """Pendientes, la más próxima primero; con el contacto que dejó la persona."""
    out = [
        {
            "uid": r.uid,
            "folio": r.folio or "",
            "terapeuta": r.therapist_id,
            "tipo": r.type_id,
            "inicio": r.start.astimezone(UTC),
            "fin": r.end.astimezone(UTC),
            "creada": r.created_at,
            "contacto": get_contact(r),
        }
        for r in _requests(request).filter(status=BookingRequest.Status.PENDIENTE).order_by("start")
    ]
    record(
        "agenda.solicitudes_listar",
        request=request,
        data={"resultados": len(out), "solicitudes": [str(r["uid"]) for r in out]},
    )
    return out


@router.post("/solicitudes/{uid}/aprobar")
@requires("agenda.editar")
def approve_request(request: HttpRequest, uid: uuid.UUID, body: ApproveIn) -> dict[str, Any]:
    """La agenda elige (o da de alta antes) al paciente; la cita queda confirmada."""
    req = get_object_or_404(_requests(request).select_related("therapist", "type"), uid=uid)
    patient = get_patient(request, body.paciente)
    room = None if body.sala is None else get_object_or_404(Room.objects, pk=body.sala)
    try:
        appt = approve(req, patient=patient, room=room, by=request.user)  # type: ignore[arg-type]
    except BookingError as exc:
        raise _booking(exc) from exc
    record("agenda.solicitud_aprobar", request=request, obj=req, data={"cita": str(appt.uid)})
    return _out(appt)


@router.post("/solicitudes/{uid}/rechazar")
@requires("agenda.editar")
def reject_request(request: HttpRequest, uid: uuid.UUID) -> dict[str, Any]:
    req = get_object_or_404(_requests(request), uid=uid)
    try:
        reject(req)
    except BookingError as exc:
        raise _booking(exc) from exc
    record("agenda.solicitud_rechazar", request=request, obj=req)
    return {}


def _notices(request: HttpRequest) -> Any:
    found = BookingNotice.objects.all()
    return found.filter(therapist_id=request.user.pk) if _is_therapist(request) else found


@router.get("/avisos")
@requires("agenda.ver")
def list_notices(request: HttpRequest) -> list[dict[str, Any]]:
    """Lo que el paciente canceló o reprogramó con su folio y nadie ha visto: la campana de Mi día."""
    out = [
        {
            "uid": n.uid,
            "tipo": n.kind,
            "nombre": notice_name(n),
            "antes": n.before.astimezone(UTC),
            "despues": n.after.astimezone(UTC) if n.after else None,
            "cita": n.request.appointment.uid if n.request.appointment else None,
            "creado": n.created_at,
        }
        for n in _notices(request).select_related("request__appointment").order_by("-created_at")
    ]
    record(
        "agenda.avisos_listar",
        request=request,
        data={"resultados": len(out), "avisos": [str(n["uid"]) for n in out]},
    )
    return out


@router.post("/avisos/{uid}/visto")
@requires("agenda.editar")
def see_notice(request: HttpRequest, uid: uuid.UUID) -> dict[str, Any]:
    notice = get_object_or_404(_notices(request), uid=uid)
    record("agenda.aviso_visto", request=request, obj=notice)
    notice.delete()
    return {}


@router.get("/ocupacion")
@requires("agenda.ver")
def room_occupancy(request: HttpRequest, desde: date, hasta: date) -> list[dict[str, Any]]:
    """Qué salas están ocupadas y cuándo, sin decir quién: para coordinar consultorios."""
    start, end = _range(request, desde, hasta)
    busy = (
        Appointment.objects.exclude(status=Appointment.Status.CANCELADA)
        .filter(room__isnull=False, start__lt=end, end__gt=start)
        .order_by("start")
        .values_list("room_id", "start", "end")
    )
    return [{"sala": room, "inicio": s, "fin": e} for room, s, e in busy]


# --- Citas recurrentes ---


class SeriesIn(AppointmentIn):
    repetir: str  # RRULE en hora local, p. ej. FREQ=WEEKLY;COUNT=10


class SeriesPatch(Schema):
    estado: Literal["cancelada"]


@router.post("/series")
@requires("agenda.editar")
def create_series(request: HttpRequest, body: SeriesIn) -> dict[str, Any]:
    """Todas las fechas o ninguna. Si alguna choca, 409 con todas las fechas que fallan."""
    _own_only(request, body.terapeuta)
    patient = get_patient(request, body.paciente)
    kind = get_object_or_404(AppointmentType.objects, pk=body.tipo, active=True)
    room = None if body.sala is None else get_object_or_404(Room.objects, pk=body.sala)
    therapist = Membership.objects.filter(user_id=body.terapeuta).select_related("user").first()
    if therapist is None:
        raise _booking(BookingError("terapeuta_invalido"))
    try:
        appts = book_series(
            _org(request),
            body.repetir,
            therapist=therapist.user,
            patient=patient,
            type=kind,
            room=room,
            start=_aware(request, body.inicio),
            created_by=request.user,
            status=body.estado,
        )
    except SeriesError as exc:
        invalid = exc.problems == [("", "regla")]
        message = _(
            "La regla de repetición no es válida (FREQ diaria, semanal o mensual, "
            "con COUNT o UNTIL, máximo 52)."
        )
        raise DeniedError(
            400 if invalid else 409,
            "regla" if invalid else "serie",
            message if invalid else _("Algunas fechas no se pueden agendar."),
            {"fechas": [] if invalid else [{"fecha": d, "code": c} for d, c in exc.problems]},
        ) from exc
    series = appts[0].series
    record(
        "agenda.serie", request=request, obj=series, data={"citas": len(appts), "terapeuta": body.terapeuta}
    )
    return {"serie": series.uid if series else None, "citas": [_out(a) for a in appts]}


@router.patch("/series/{uid}")
@requires("agenda.editar")
def cancel_series_view(request: HttpRequest, uid: uuid.UUID, body: SeriesPatch) -> dict[str, int]:
    """Cancela las citas de la serie que aún no empiezan."""
    series = get_object_or_404(AppointmentSeries.objects, uid=uid)
    first = series.appointments.first()
    if first is not None and _is_therapist(request) and first.therapist_id != request.user.pk:
        raise Http404
    count = cancel_series(series, after=timezone.now())
    record("agenda.serie_cancelar", request=request, obj=series, data={"canceladas": count})
    return {"canceladas": count}


# --- Feed iCal ---


@router.post("/ical")
@requires("agenda.ver")
def new_feed(request: HttpRequest) -> dict[str, str]:
    """Token nuevo (el anterior deja de servir). La URL solo se muestra esta vez."""
    member: Membership = request.membership  # type: ignore[attr-defined]
    if member.role not in THERAPIST_ROLES:
        raise _booking(BookingError("terapeuta_invalido"))
    token = secrets.token_urlsafe(32)
    Membership.objects.filter(pk=member.pk).update(ical_token_hash=hash_token(token))
    record("agenda.ical_token", request=request)
    return {"url": request.build_absolute_uri(f"/api/agenda/ical/{token}.ics")}


@router.delete("/ical")
@requires("agenda.ver")
def revoke_feed(request: HttpRequest) -> dict[str, Any]:
    member: Membership = request.membership  # type: ignore[attr-defined]
    Membership.objects.filter(pk=member.pk).update(ical_token_hash="")  # nosec B106  # vacío = revocado
    record("agenda.ical_revocar", request=request)
    return {}


@router.get("/ical/{token}")
@public
def feed(request: HttpRequest, token: str) -> HttpResponse:
    """Sin sesión: lo piden Google, Apple u Outlook. El token es la única llave."""
    member = Membership.unscoped.filter(ical_token_hash=hash_token(token.removesuffix(".ics"))).first()
    if not token.endswith(".ics") or member is None:
        raise Http404
    body = ical.build(member, request.get_host())
    record("agenda.ical", organization_id=member.organization_id, actor_id=member.user_id)
    return HttpResponse(body, content_type="text/calendar; charset=utf-8")


# --- Mi día ---


def _add_tests(citas: list[dict[str, Any]]) -> None:
    """La prueba de cada cita (por su tipo) y, si ya se aplicó, el uid del resultado (fase 8d).
    Solo columnas en claro: Mi día decide el botón sin descifrar nada."""
    with_test = AppointmentType.objects.filter(pk__in={c["tipo"] for c in citas}, assessment__isnull=False)
    tests = dict(with_test.values_list("pk", "assessment_id"))
    versions = dict(
        TemplateVersion.objects.filter(template_id__in=tests.values())
        .values("template_id")
        .annotate(last=Max("version"))
        .values_list("template_id", "last")
    )
    applied = Result.objects.filter(appointment_uid__in=[c["uid"] for c in citas])
    done = dict(applied.values_list("appointment_uid", "uid"))
    for cita in citas:
        test = tests.get(cita["tipo"])
        cita["prueba"] = {"id": test, "version": versions[test]} if test else None
        cita["resultado"] = done.get(cita["uid"])


def _records_of(visible: set[int], patient_ids: set[int]) -> dict[int, list[uuid.UUID]]:
    """Los expedientes que puedo ver de cada paciente, del más viejo al más nuevo."""
    records_of: dict[int, list[uuid.UUID]] = {}
    links = RecordPatient.objects.filter(patient_id__in=patient_ids).order_by("record_id")
    for patient_id, rid, uid in links.values_list("patient_id", "record_id", "record__uid"):
        if rid in visible:
            records_of.setdefault(patient_id, []).append(uid)
    return records_of


@today_router.get("/siguiente")
@requires("expedientes.ver")
def next_session(request: HttpRequest, alcance: Literal["hoy", "proxima"] = "hoy") -> dict[str, Any]:
    """Mi cita en curso o la siguiente (con `hoy`, solo del día de la organización) y los expedientes
    de su paciente: Inicio muestra lo anotado «Para la siguiente sesión», que descifra el navegador."""
    now = timezone.now()
    appts = _visible().filter(therapist_id=request.user.pk, end__gt=now)
    appts = appts.exclude(status__in=[Appointment.Status.CANCELADA, Appointment.Status.NO_ASISTIO])
    if alcance == "hoy":
        tz = ZoneInfo(_org(request).time_zone)
        tomorrow = now.astimezone(tz).date() + timedelta(days=1)
        appts = appts.filter(start__lt=datetime.combine(tomorrow, time(), tz))
    appt = appts.order_by("start").first()
    cita = None
    if appt is not None:
        cita = _out(appt)
        cita["expedientes"] = _records_of(my_record_ids(request), {appt.patient_id}).get(appt.patient_id, [])
    record("agenda.siguiente", request=request, data={"alcance": alcance, "hay": cita is not None})
    return {"cita": cita}


@today_router.get("")
@requires("agenda.ver")
def my_day(request: HttpRequest) -> dict[str, Any]:
    """Mis citas de hoy (la recepcionista: todas), y para roles clínicos lo del tablero y los
    expedientes de cada paciente (para abrir "Para la siguiente sesión")."""
    tz = ZoneInfo(_org(request).time_zone)
    start = datetime.combine(timezone.now().astimezone(tz).date(), time(), tz)
    appts = _visible().filter(start__gte=start, start__lt=start + timedelta(days=1)).order_by("start")
    role = request.membership.role  # type: ignore[attr-defined]
    if role != Role.RECEPCIONISTA:
        appts = appts.filter(therapist_id=request.user.pk)
    citas = [_out(a) for a in appts]
    out: dict[str, Any] = {"citas": citas}
    if can(role, "expedientes.ver"):
        visible = my_record_ids(request)
        # Mis notas de hoy, solo columnas en claro. La más reciente por expediente es
        # «la nota de esa sesión»: la nota no guarda a qué cita pertenece.
        today_notes = {
            exp: {"uid": uid, "expediente": exp, "firmada": signed is not None}
            for rid, exp, uid, signed in Note.objects.filter(
                author_id=request.user.pk,
                created_at__gte=start,
                created_at__lt=start + timedelta(days=1),
            )
            .order_by("created_at")
            .values_list("record_id", "record__uid", "uid", "signed_at")
            if rid in visible
        }
        records_of = _records_of(visible, {c["paciente"] for c in citas})
        for cita in citas:
            cita["expedientes"] = records_of.get(cita["paciente"], [])
            cita["nota"] = next((today_notes[e] for e in cita["expedientes"] if e in today_notes), None)
        if can(role, "pruebas.ver"):
            _add_tests(citas)
        out |= attention(request, visible)
    record("agenda.mi_dia", request=request, data={"citas": len(citas)})
    return out


# --- Anticipos y pagos (fase 10f). Capa A: el recibo no es comprobante fiscal. ---


class PaymentIn(Schema):
    monto: Decimal = Field(gt=0, max_digits=10, decimal_places=2)
    tipo: Payment.Kind
    metodo: Payment.Method


def _cita_visible(request: HttpRequest, uid: uuid.UUID) -> Appointment:
    appt: Appointment | None = _visible().filter(uid=uid).first()
    if appt is None or (_is_therapist(request) and appt.therapist_id != request.user.pk):
        raise Http404
    return appt


def _pago_visible(request: HttpRequest, uid: uuid.UUID) -> Payment:
    pago: Payment | None = (
        Payment.objects.select_related("appointment__patient", "appointment__type").filter(uid=uid).first()
    )
    if pago is None:
        raise Http404
    _cita_visible(request, pago.appointment.uid)
    return pago


def _pago_out(p: Payment) -> dict[str, Any]:
    return {
        "uid": p.uid,
        "numero": p.number,
        "monto": f"{p.amount:.2f}",
        "tipo": p.kind,
        "metodo": p.method,
        "pagado": p.paid_at.astimezone(UTC),
        "anulado": p.voided_at is not None,
    }


def _resumen(appt: Appointment) -> dict[str, Any]:
    pagos = list(Payment.objects.filter(appointment=appt).order_by("number"))
    precio = appt.price if appt.price is not None else appt.type.price
    pagado = sum((p.amount for p in pagos if p.voided_at is None), Decimal("0"))
    return {
        "precio": f"{precio:.2f}",
        "pagado": f"{pagado:.2f}",
        "saldo": f"{precio - pagado:.2f}",
        "moneda": get_country_pack().currency,
        "pagos": [_pago_out(p) for p in pagos],
    }


@router.get("/citas/{uid}/pagos")
@requires("pagos.ver")
def list_payments(request: HttpRequest, uid: uuid.UUID) -> dict[str, Any]:
    out = _resumen(_cita_visible(request, uid))
    record("pago.listar", request=request, data={"pagos": len(out["pagos"])})
    return out


@router.post("/citas/{uid}/pagos")
@requires("pagos.registrar")
def register_payment(request: HttpRequest, uid: uuid.UUID, body: PaymentIn) -> dict[str, Any]:
    appt = _cita_visible(request, uid)
    if appt.status == Appointment.Status.CANCELADA:
        raise DeniedError(409, "cancelada", _("No se cobra una cita cancelada."))
    try:
        with transaction.atomic():
            # shortcut: el número se toma con MAX+1; dos cobros al mismo tiempo chocan con la
            # restricción única y el segundo recibe 409 (reintentar). Un contador por org si hace falta.
            number = (Payment.objects.aggregate(Max("number"))["number__max"] or 0) + 1
            pago = Payment.objects.create(
                organization=_org(request),
                appointment=appt,
                number=number,
                amount=body.monto,
                kind=body.tipo,
                method=body.metodo,
                created_by=request.user,
            )
    except IntegrityError as exc:
        raise DeniedError(
            409, "numero", _("Otro recibo se registró al mismo tiempo. Intenta de nuevo.")
        ) from exc
    record(
        "pago.alta",
        request=request,
        obj=pago,
        data={"tipo": pago.kind, "metodo": pago.method, "monto": f"{pago.amount:.2f}"},
    )
    return _pago_out(pago)


@router.post("/pagos/{uid}/anular")
@requires("pagos.anular")
def void_payment(request: HttpRequest, uid: uuid.UUID) -> dict[str, Any]:
    pago = _pago_visible(request, uid)
    if pago.voided_at is not None:
        raise DeniedError(409, "anulado", _("Ese recibo ya está anulado."))
    pago.voided_at = timezone.now()
    pago.voided_by = request.user  # type: ignore[assignment]
    pago.save(update_fields=["voided_at", "voided_by"])
    record("pago.anular", request=request, obj=pago, data={"numero": pago.number})
    return _pago_out(pago)


@router.post("/pagos/{uid}/recibo")
@requires("pagos.ver")
def payment_receipt(request: HttpRequest, uid: uuid.UUID) -> dict[str, Any]:
    """Datos del recibo para el PDF que arma el navegador. Solo capa A: sin notas."""
    pago = _pago_visible(request, uid)
    appt = pago.appointment
    data = get_data(appt.patient)
    record("pago.recibo", request=request, obj=pago, data={"numero": pago.number})
    return {
        "numero": pago.number,
        "monto": f"{pago.amount:.2f}",
        "moneda": get_country_pack().currency,
        "tipo": pago.kind,
        "metodo": pago.method,
        "fecha": pago.paid_at.astimezone(UTC),
        "anulado": pago.voided_at is not None,
        "paciente": f"{data.get('nombres', '')} {data.get('apellidos', '')}".strip(),
        "concepto": appt.type.name,
        "cita": appt.start.astimezone(UTC),
    }
