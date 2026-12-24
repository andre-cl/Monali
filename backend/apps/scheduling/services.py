"""Reglas de reserva. Toda cita pasa por aquí (API, seed, series recurrentes)."""

import hmac
import json
import secrets
from collections.abc import Container
from datetime import UTC, date, datetime, time, timedelta
from itertools import islice
from typing import Any
from zoneinfo import ZoneInfo

from dateutil.relativedelta import relativedelta
from dateutil.rrule import rrulestr
from django.db import IntegrityError, transaction
from django.db.models import F, QuerySet
from django.utils import timezone

from apps.accounts.models import User
from apps.core_country import get_country_pack
from apps.crypto.master import decrypt_server, encrypt_server
from apps.notifications.services import datos_aviso, notify
from apps.orgs.models import Membership, Organization, Role, Room
from apps.orgs.services import hash_token
from apps.patients.models import Patient
from apps.patients.services import full_name, get_data, mark_attended
from apps.scheduling.models import (
    Appointment,
    AppointmentSeries,
    AppointmentType,
    AvailabilityException,
    AvailabilityRule,
    BookingNotice,
    BookingRequest,
)

# Quién puede tener citas: el administrador también atiende (consultorio de una persona).
THERAPIST_ROLES = (Role.ADMIN, Role.TERAPEUTA)


class BookingError(Exception):
    """`code` es el código del 409 que ve el cliente."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _open(
    tz: ZoneInfo,
    rules: list[AvailabilityRule],
    exceptions: list[AvailabilityException],
    start: datetime,
    end: datetime,
    holidays: Container[date] = (),
) -> bool:
    """¿El terapeuta atiende de `start` a `end`? Lo usan `book` (una cita) y `free_slots` (muchas).
    `holidays`: días locales cerrados por festivo; un horario extra los abre igual."""
    if any(e.kind == "bloqueo" and e.start < end and e.end > start for e in exceptions):
        return False
    if any(e.kind == "extra" and e.start <= start and e.end >= end for e in exceptions):
        return True
    local_start, local_end = start.astimezone(tz), end.astimezone(tz)
    if local_start.date() != local_end.date():  # shortcut: sin citas que crucen la medianoche
        return False
    if local_start.date() in holidays:
        return False
    return any(
        r.weekday == local_start.weekday()
        and r.start_time <= local_start.time()
        and r.end_time >= local_end.time()
        for r in rules
    )


def _closed_days(membership: Membership, first: date, last: date) -> set[date]:
    """Los festivos del país entre `first` y `last`, si esta persona no los trabaja."""
    if membership.works_holidays:
        return set()
    pack = get_country_pack()
    return {d for year in range(first.year, last.year + 1) for d in pack.holidays(year)}


def _available(org: Organization, membership: Membership, start: datetime, end: datetime) -> bool:
    therapist_id = membership.user_id
    exceptions = AvailabilityException.unscoped.filter(
        organization=org, therapist_id=therapist_id, start__lt=end, end__gt=start
    )
    rules = AvailabilityRule.unscoped.filter(organization=org, therapist_id=therapist_id)
    tz = ZoneInfo(org.time_zone)
    day = start.astimezone(tz).date()
    holidays = _closed_days(membership, day, day)
    return _open(tz, list(rules), list(exceptions), start, end, holidays)


def _others(appt: Appointment) -> "QuerySet[Appointment]":
    """Las demás citas activas de la organización."""
    others = Appointment.unscoped.filter(organization=appt.organization).exclude(
        status=Appointment.Status.CANCELADA
    )
    return others.exclude(pk=appt.pk) if appt.pk is not None else others


def _check(appt: Appointment) -> None:
    """Las reglas, en el orden en que se explican mejor al usuario. Lanza BookingError."""
    org = appt.organization
    # Candados siempre en el mismo orden, sala y luego terapeuta: dos reservas de la misma sala
    # se esperan (y la segunda ve el choque) en vez de insertar a la vez y trabarse en
    # PostgreSQL (deadlock entre las dos restricciones EXCLUDE).
    if appt.room_id is not None:
        Room.unscoped.select_for_update().filter(pk=appt.room_id).first()
    membership = (
        Membership.unscoped.select_for_update()  # una reserva a la vez por terapeuta
        .filter(organization=org, user_id=appt.therapist_id, role__in=THERAPIST_ROLES)
        .first()
    )
    if membership is None:
        raise BookingError("terapeuta_invalido")
    modality, has_room = appt.type.modality, appt.room_id is not None
    if (modality == AppointmentType.Modality.EN_LINEA and has_room) or (
        modality == AppointmentType.Modality.PRESENCIAL and not has_room
    ):
        raise BookingError("sala")
    if not _available(org, membership, appt.start, appt.end):
        raise BookingError("fuera_de_horario")
    others = _others(appt)
    overlapping = others.filter(start__lt=appt.end, end__gt=appt.start)
    if appt.room_id is not None and overlapping.filter(room_id=appt.room_id).exists():
        raise BookingError("consultorio")
    if overlapping.filter(therapist_id=appt.therapist_id).exists():
        raise BookingError("terapeuta")
    gap = timedelta(minutes=membership.buffer_minutes)
    if (
        gap
        and others.filter(
            therapist_id=appt.therapist_id, start__lt=appt.end + gap, end__gt=appt.start - gap
        ).exists()
    ):
        raise BookingError("descanso")


def _save(appt: Appointment) -> Appointment:
    if appt.status == Appointment.Status.COMPLETADA and appt.price is None:
        appt.price = appt.type.price  # se congela al completar (fase 11a): los ingresos no cambian después
    try:
        with transaction.atomic():
            appt.save()
    except IntegrityError as exc:  # la base vio el choque que la revisión no alcanzó a ver
        overlapping = _others(appt).filter(start__lt=appt.end, end__gt=appt.start)
        in_room = appt.room_id is not None and overlapping.filter(room_id=appt.room_id).exists()
        raise BookingError("consultorio" if in_room else "terapeuta") from exc
    return appt


def book(
    org: Organization,
    *,
    therapist: User,
    patient: Patient,
    type: AppointmentType,  # así se llama en la API
    room: Room | None,
    start: datetime,
    created_by: User,
    status: str = Appointment.Status.SOLICITADA,
) -> Appointment:
    start = start.replace(second=0, microsecond=0)
    appt = Appointment(
        organization=org,
        therapist=therapist,
        patient=patient,
        type=type,
        room=room,
        start=start,
        end=start + timedelta(minutes=type.duration_minutes),
        status=status,
        created_by=created_by,
    )
    with transaction.atomic():
        _check(appt)
        return _save(appt)


def change(appt: Appointment, **fields: Any) -> Appointment:
    """Reprogramar (`start`), cambiar sala o estado. Si la cita queda activa, se revisa todo
    otra vez; cancelar no necesita revisión. Una cita completada ya pasó: no se toca."""
    if appt.status == Appointment.Status.COMPLETADA:
        raise BookingError("completada")
    aviso = _aviso_del_cambio(appt, fields)
    for name, value in fields.items():
        setattr(appt, name, value)
    if "start" in fields:
        appt.start = appt.start.replace(second=0, microsecond=0)
        appt.end = appt.start + timedelta(minutes=appt.type.duration_minutes)
    appt.updated_at = timezone.now()
    with transaction.atomic():
        if appt.status != Appointment.Status.CANCELADA:
            _check(appt)
        saved = _save(appt)
        if appt.status == Appointment.Status.COMPLETADA:
            mark_attended([appt.patient_id], appt.start)
        if aviso:
            notify(
                appt.organization, aviso, get_data(appt.patient), ref=str(appt.uid), datos=datos_aviso(appt)
            )
        return saved


def _aviso_del_cambio(appt: Appointment, fields: dict[str, Any]) -> str:
    """Evento que la cita merece avisar, o "" si el cambio no es real (repetir no avisa)."""
    if fields.get("status") == Appointment.Status.CANCELADA and appt.status != Appointment.Status.CANCELADA:
        return "cancelada"
    start = fields.get("start")
    if start is not None and start.replace(second=0, microsecond=0) != appt.start:
        return "reprogramada"
    return ""


# --- Citas recurrentes ---

MAX_OCCURRENCES = 52
_RULE_PARTS = {"FREQ", "INTERVAL", "COUNT", "UNTIL", "BYDAY"}


class SeriesError(Exception):
    """`problems`: [(fecha local AAAA-MM-DD, código)]. La fecha va vacía si la regla es inválida."""

    def __init__(self, problems: list[tuple[str, str]]) -> None:
        super().__init__(problems)
        self.problems = problems


def _occurrences(rule: str, first: datetime) -> list[datetime]:
    """Fechas LOCALES sin zona: así "martes 10:00" sigue a las 10:00 tras el cambio de horario."""
    try:
        parts = dict(part.split("=", 1) for part in rule.upper().split(";"))
        if (
            not set(parts) <= _RULE_PARTS
            or parts.get("FREQ") not in {"DAILY", "WEEKLY", "MONTHLY"}
            or not ({"COUNT", "UNTIL"} & set(parts))
        ):
            raise ValueError(rule)
        dates = list(islice(rrulestr(f"RRULE:{rule.upper()}", dtstart=first), MAX_OCCURRENCES + 1))
    except ValueError as exc:
        raise SeriesError([("", "regla")]) from exc
    if not dates or len(dates) > MAX_OCCURRENCES:
        raise SeriesError([("", "regla")])
    return dates


def book_series(org: Organization, rule: str, *, start: datetime, **kwargs: Any) -> list[Appointment]:
    """Todas las fechas de la regla o ninguna. Si alguna falla, SeriesError con TODAS las que fallan."""
    tz = ZoneInfo(org.time_zone)
    local_first = start.astimezone(tz).replace(tzinfo=None, second=0, microsecond=0)
    problems: list[tuple[str, str]] = []
    booked: list[Appointment] = []
    with transaction.atomic():
        series = AppointmentSeries.unscoped.create(
            organization=org, rrule=rule.upper(), created_by=kwargs["created_by"]
        )
        for local in _occurrences(rule, local_first):
            aware = local.replace(tzinfo=tz)
            if (
                aware.astimezone(UTC).astimezone(tz).replace(tzinfo=None) != local
            ):  # hueco del cambio de horario
                problems.append((local.date().isoformat(), "hora_inexistente"))
                continue
            try:
                with transaction.atomic():
                    appt = book(org, start=aware, **kwargs)
                    appt.series = series
                    appt.save(update_fields=["series"])
                    booked.append(appt)
            except BookingError as exc:
                problems.append((local.date().isoformat(), exc.code))
        if problems:
            transaction.set_rollback(True)
    if problems:
        raise SeriesError(problems)
    return booked


def cancel_series(series: AppointmentSeries, *, after: datetime) -> int:
    """Cancela las citas de la serie que empiezan después de `after`."""
    # Las completadas ya pasaron (aunque se marcaran antes de su hora): no se cancelan.
    closed = [Appointment.Status.CANCELADA, Appointment.Status.COMPLETADA]
    future = series.appointments.exclude(status__in=closed).filter(start__gte=after)
    with transaction.atomic():
        # Una serie es de un solo paciente: basta con la primera cita para saber a quién avisar.
        primera = future.select_related("patient").order_by("start").first()
        count: int = future.update(status=Appointment.Status.CANCELADA, updated_at=timezone.now())
        if primera is not None:  # un solo aviso por serie, no uno por cita
            notify(
                series.organization,
                "serie_cancelada",
                get_data(primera.patient),
                ref=str(series.uid),
                datos=datos_aviso(primera),
            )
    return count


# --- Página pública de reserva (fase 10a) ---

# shortcut: rejilla fija de media hora en hora local; si alguien la pide distinta, hacerla por organización.
SLOT_STEP = timedelta(minutes=30)


def booking_limit(org: Organization, now: datetime) -> date:
    """Último día local que se ofrece en línea: hoy más `booking_months` (31 ene + 1 → 28 feb)."""
    return now.astimezone(ZoneInfo(org.time_zone)).date() + relativedelta(months=org.booking_months)


def free_slots(
    org: Organization,
    therapist_id: int,
    type: AppointmentType,
    first: date,
    last: date,
    *,
    now: datetime | None = None,
    ignore: Appointment | BookingRequest | None = None,
) -> list[datetime]:
    """Inicios (UTC) donde cabe una cita de `type` entre los días locales `first` y `last`: dentro
    del horario, sin citas activas ni solicitudes pendientes del terapeuta (con su descanso) y en
    el futuro. Las salas no cuentan: la presencial la elige la agenda al aprobar, y ahí `book` revisa."""
    membership = Membership.unscoped.filter(
        organization=org, user_id=therapist_id, role__in=THERAPIST_ROLES
    ).first()
    now = now or timezone.now()
    # Pedir y reprogramar validan contra estos huecos: el límite de la ventana vale para ambos.
    last = min(last, booking_limit(org, now))
    if membership is None or last < first:
        return []
    tz = ZoneInfo(org.time_zone)
    length, gap = timedelta(minutes=type.duration_minutes), timedelta(minutes=membership.buffer_minutes)
    begin = datetime.combine(first, time(), tz) - length - gap
    finish = datetime.combine(last + timedelta(days=1), time(), tz) + length + gap
    rules = list(AvailabilityRule.unscoped.filter(organization=org, therapist_id=therapist_id))
    exceptions = list(
        AvailabilityException.unscoped.filter(
            organization=org, therapist_id=therapist_id, start__lt=finish, end__gt=begin
        )
    )
    window = {"organization": org, "therapist_id": therapist_id, "start__lt": finish, "end__gt": begin}
    # `ignore`: la cita o solicitud que se está moviendo no se estorba a sí misma.
    appts = Appointment.unscoped.filter(**window).exclude(status=Appointment.Status.CANCELADA)
    pending = BookingRequest.unscoped.filter(**window, status=BookingRequest.Status.PENDIENTE)
    if isinstance(ignore, Appointment):
        appts = appts.exclude(pk=ignore.pk)
    elif ignore is not None:
        pending = pending.exclude(pk=ignore.pk)
    busy = [*appts.values_list("start", "end"), *pending.values_list("start", "end")]
    holidays = _closed_days(membership, first, last)
    slots = []
    for offset in range((last - first).days + 1):
        local = datetime.combine(first + timedelta(days=offset), time())
        while local.date() == first + timedelta(days=offset):
            start = local.replace(tzinfo=tz).astimezone(UTC)
            end = start + length
            if (
                start.astimezone(tz).replace(tzinfo=None) == local  # no cae en el hueco del cambio de horario
                and start > now
                and _open(tz, rules, exceptions, start, end, holidays)
                and not any(s < end + gap and e > start - gap for s, e in busy)
            ):
                slots.append(start)
            local += SLOT_STEP
    return slots


def _contact_context(req: BookingRequest) -> str:
    return f"booking:{req.uid}"


def get_contact(req: BookingRequest) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(decrypt_server(bytes(req.contact_env), _contact_context(req)))
    return data


# Crockford base32: sin I, L, O ni U, para dictarlo por teléfono sin confusiones.
FOLIO_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_FOLIO_TYPOS = str.maketrans("OIL", "011", "- ")
MAX_FAILED_CHECKS = 5


def new_code() -> str:
    """El código de verificación del folio: 6 dígitos. Se entrega una vez; se guarda su hash."""
    return f"{secrets.randbelow(10**6):06d}"


def _hold(
    org: Organization,
    therapist_id: int,
    type: AppointmentType,
    start: datetime,
    *,
    now: datetime | None,
    ignore: Appointment | BookingRequest | None = None,
) -> None:
    """Dentro de una transacción: candado por terapeuta y el inicio debe ser un hueco libre.
    Una solicitud a la vez por terapeuta: la segunda ve el hueco ya apartado."""
    Membership.unscoped.select_for_update().filter(organization=org, user_id=therapist_id).first()
    day = start.astimezone(ZoneInfo(org.time_zone)).date()
    if start not in free_slots(org, therapist_id, type, day, day, now=now, ignore=ignore):
        raise BookingError("hueco")


def request_booking(
    org: Organization,
    therapist: User,
    type: AppointmentType,
    start: datetime,
    contact: dict[str, str],
    *,
    code: str = "",
    now: datetime | None = None,
) -> BookingRequest:
    """Solo en un hueco que `free_slots` ofrecería; si no, BookingError("hueco"). Sin `code` no
    se puede consultar con folio."""
    start = start.astimezone(UTC)
    with transaction.atomic():
        _hold(org, therapist.pk, type, start, now=now)
        req = BookingRequest(
            organization=org,
            therapist=therapist,
            type=type,
            start=start,
            end=start + timedelta(minutes=type.duration_minutes),
            folio="".join(secrets.choice(FOLIO_ALPHABET) for _i in range(8)),  # 40 bits: no choca
            code_hash=hash_token(code) if code else "",
        )
        req.contact_env = encrypt_server(
            json.dumps(contact, ensure_ascii=False).encode(), _contact_context(req)
        )
        req.save()
        notify(org, "solicitud_recibida", contact, ref=req.folio or "", datos=datos_aviso(req))
        return req


def find_by_folio(org: Organization, folio: str, code: str) -> BookingRequest:
    """BookingError("folio") si no existe, el código no coincide o ya se bloqueó: no dice cuál.
    A los MAX_FAILED_CHECKS códigos malos el folio queda bloqueado (la agenda sí lo atiende)."""
    folio = folio.upper().translate(_FOLIO_TYPOS)
    req: BookingRequest | None = (
        BookingRequest.unscoped.select_related("appointment", "type", "therapist")
        .filter(organization=org, folio=folio)
        .first()
    )
    if req is None:
        raise BookingError("folio")
    ok = bool(req.code_hash) and hmac.compare_digest(req.code_hash, hash_token(code))
    if not ok or req.failed_checks >= MAX_FAILED_CHECKS:
        if not ok:
            BookingRequest.unscoped.filter(pk=req.pk).update(failed_checks=F("failed_checks") + 1)
        raise BookingError("folio")
    return req


_ACTIVE = (Appointment.Status.SOLICITADA, Appointment.Status.CONFIRMADA)


def can_change(req: BookingRequest, now: datetime | None = None) -> bool:
    """Una solicitud pendiente, siempre; una cita activa, hasta `cancel_min_hours` antes."""
    if req.status == BookingRequest.Status.PENDIENTE:
        return True
    appt = req.appointment
    if appt is None or appt.status not in _ACTIVE:
        return False
    hours = req.organization.cancel_min_hours
    return appt.start - (now or timezone.now()) >= timedelta(hours=hours)


def _active_appointment(req: BookingRequest, now: datetime | None) -> Appointment:
    if req.appointment is None or req.appointment.status not in _ACTIVE:
        raise BookingError("solicitud")
    if not can_change(req, now):
        raise BookingError("politica")
    return req.appointment


def patient_cancel(req: BookingRequest, *, now: datetime | None = None) -> None:
    with transaction.atomic():
        if req.status == BookingRequest.Status.PENDIENTE:
            name = _contact_name(req)  # antes de cerrar: _close olvida el contacto
            _close(req, BookingRequest.Status.CANCELADA)
            _notice(req, BookingNotice.Kind.CANCELO, name, req.start)
        else:
            appt = _active_appointment(req, now)
            before = appt.start
            change(appt, status=Appointment.Status.CANCELADA)
            _notice(req, BookingNotice.Kind.CANCELO, full_name(appt.patient), before)


def patient_reschedule(req: BookingRequest, start: datetime, *, now: datetime | None = None) -> None:
    """A otro hueco libre. Una cita aprobada conserva su sala y `change` la revisa como siempre;
    la confirmación de asistencia se pierde: era para la hora anterior."""
    start = start.astimezone(UTC)
    with transaction.atomic():
        if req.status == BookingRequest.Status.PENDIENTE:
            _hold(req.organization, req.therapist_id, req.type, start, now=now, ignore=req)
            end = start + timedelta(minutes=req.type.duration_minutes)
            moved = BookingRequest.unscoped.filter(pk=req.pk, status=BookingRequest.Status.PENDIENTE).update(
                start=start, end=end
            )
            if not moved:
                raise BookingError("solicitud")
            _notice(req, BookingNotice.Kind.REPROGRAMO, _contact_name(req), req.start, start)
            return
        appt = _active_appointment(req, now)
        _hold(req.organization, appt.therapist_id, appt.type, start, now=now, ignore=appt)
        before = appt.start
        change(appt, start=start, patient_confirmed_at=None)
        _notice(req, BookingNotice.Kind.REPROGRAMO, full_name(appt.patient), before, appt.start)


def _contact_name(req: BookingRequest) -> str:
    contact = get_contact(req)
    return f"{contact.get('nombres', '')} {contact.get('apellidos', '')}".strip()


def _notice(
    req: BookingRequest, kind: str, name: str, before: datetime, after: datetime | None = None
) -> None:
    """Para la campana de Mi día: solo lo que hace el paciente; lo que cambia la agenda ya lo sabe."""
    notice = BookingNotice(
        organization_id=req.organization_id,
        therapist_id=req.therapist_id,
        request=req,
        kind=kind,
        before=before,
        after=after,
    )
    notice.name_env = encrypt_server(name.encode(), notice_context(notice))
    notice.save()


def notice_context(notice: BookingNotice) -> str:
    return f"aviso:{notice.uid}"


def notice_name(notice: BookingNotice) -> str:
    return decrypt_server(bytes(notice.name_env), notice_context(notice)).decode()


def patient_confirm(req: BookingRequest) -> None:
    appt = req.appointment
    if req.status != BookingRequest.Status.APROBADA or appt is None or appt.status not in _ACTIVE:
        raise BookingError("solicitud")
    appt.patient_confirmed_at = timezone.now()
    appt.save(update_fields=["patient_confirmed_at"])


def _close(req: BookingRequest, status: str, **fields: Any) -> None:
    """El UPDATE condicionado es el candado: de dos clics (aprobar y rechazar), uno gana."""
    closed = BookingRequest.unscoped.filter(pk=req.pk, status=BookingRequest.Status.PENDIENTE).update(
        status=status, contact_env=None, **fields
    )
    if not closed:
        raise BookingError("solicitud")


def approve(req: BookingRequest, *, patient: Patient, room: Room | None, by: User) -> Appointment:
    """Agenda la cita ya confirmada con las reglas de siempre; si choca, la solicitud sigue pendiente."""
    if req.status != BookingRequest.Status.PENDIENTE:
        raise BookingError("solicitud")
    with transaction.atomic():
        appt = book(
            req.organization,
            therapist=req.therapist,
            patient=patient,
            type=req.type,
            room=room,
            start=req.start,
            created_by=by,
            status=Appointment.Status.CONFIRMADA,
        )
        _close(req, BookingRequest.Status.APROBADA, appointment=appt)
        # Se lee después de cerrar: _close vacía contact_env en la base; el objeto en memoria lo conserva.
        notify(req.organization, "aprobada", get_contact(req), ref=str(appt.uid), datos=datos_aviso(appt))
        return appt


def reject(req: BookingRequest) -> None:
    _close(req, BookingRequest.Status.RECHAZADA)
    notify(req.organization, "rechazada", get_contact(req), ref=req.folio or "", datos=datos_aviso(req))
