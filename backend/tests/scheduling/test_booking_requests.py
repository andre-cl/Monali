"""Fase 10a: huecos libres, solicitudes públicas de cita y su aprobación."""

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from django.test import Client

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.orgs.models import Membership, Role
from apps.scheduling.models import Appointment, AvailabilityException, BookingRequest
from apps.scheduling.services import BookingError, book, free_slots, request_booking
from tests.conftest import database_contains, post
from tests.scheduling.conftest import CONTACT, TZ, Agenda, book_kwargs, future_monday, local

pytestmark = pytest.mark.django_db

BEFORE = datetime(2026, 11, 1, tzinfo=UTC)  # "ahora" de las pruebas de servicio: antes de la semana


def _times(slots: list[datetime]) -> list[str]:
    return [s.astimezone(TZ).strftime("%H:%M") for s in slots]


def _slots(a: Agenda, day: int = 0, therapist: User | None = None, now: datetime = BEFORE) -> list[datetime]:
    first = local(day, 0).date()
    return free_slots(a.org, (therapist or a.therapists[0]).pk, a.type, first, first, now=now)


# --- Huecos libres ---


def test_slots_follow_the_weekly_rule_every_half_hour(agenda: Agenda) -> None:
    times = _times(_slots(agenda))
    # Horario de 8 a 20 y citas de 50 min: la última empieza 19:00 (19:30 terminaría 20:20).
    assert (times[0], times[1], times[-1], len(times)) == ("08:00", "08:30", "19:00", 23)


def test_slots_skip_appointments_with_their_buffer(agenda: Agenda) -> None:
    book(agenda.org, **book_kwargs(agenda))  # 10:00 a 10:50
    times = _times(_slots(agenda))
    assert {"09:30", "10:00", "10:30"}.isdisjoint(times)
    assert {"09:00", "11:00"} <= set(times)
    Membership.unscoped.filter(user=agenda.therapists[0]).update(buffer_minutes=15)
    times = _times(_slots(agenda))
    assert {"09:00", "11:00"}.isdisjoint(times)  # 9:50 + 15 > 10:00; 10:50 + 15 > 11:00
    assert "11:30" in times


def test_cancelled_appointments_free_their_slot(agenda: Agenda) -> None:
    appt = book(agenda.org, **book_kwargs(agenda))
    appt.status = Appointment.Status.CANCELADA
    appt.save()
    assert "10:00" in _times(_slots(agenda))


def test_slots_respect_blocks_extras_and_the_past(agenda: Agenda) -> None:
    therapist = agenda.therapists[0]
    AvailabilityException.unscoped.create(
        organization=agenda.org, therapist=therapist, start=local(0, 8), end=local(0, 12), kind="bloqueo"
    )
    AvailabilityException.unscoped.create(
        organization=agenda.org, therapist=therapist, start=local(0, 20), end=local(0, 22), kind="extra"
    )
    times = _times(_slots(agenda))
    assert (times[0], times[-1]) == ("12:00", "21:00")
    assert _times(_slots(agenda, now=local(0, 15, 10)))[0] == "15:30"  # nada en el pasado


def test_slots_stop_at_the_booking_window(agenda: Agenda) -> None:
    agenda.org.booking_months = 1
    agenda.org.save()
    # "Ahora" es el 31 de octubre en la clínica: con un mes, el último día es el 30 de noviembre.
    slots = free_slots(
        agenda.org, agenda.therapists[0].pk, agenda.type, date(2026, 11, 30), date(2026, 12, 1), now=BEFORE
    )
    assert slots and {s.astimezone(TZ).date() for s in slots} == {date(2026, 11, 30)}
    late = datetime(2026, 12, 1, 10, tzinfo=TZ)
    with pytest.raises(BookingError) as exc:
        request_booking(agenda.org, agenda.therapists[0], agenda.type, late, CONTACT, now=BEFORE)
    assert exc.value.code == "hueco"


def test_pending_requests_hold_their_slot(agenda: Agenda) -> None:
    request_booking(agenda.org, agenda.therapists[0], agenda.type, local(0, 10), CONTACT, now=BEFORE)
    assert "10:00" not in _times(_slots(agenda))
    assert "10:00" in _times(_slots(agenda, therapist=agenda.therapists[1]))  # el otro terapeuta, libre


def test_a_request_must_land_on_a_free_slot(agenda: Agenda) -> None:
    request_booking(agenda.org, agenda.therapists[0], agenda.type, local(0, 10), CONTACT, now=BEFORE)
    for start in (
        local(0, 10),
        local(0, 10, 15),
        local(0, 22),
    ):  # ocupado, fuera de la rejilla, fuera de horario
        with pytest.raises(BookingError) as exc:
            request_booking(agenda.org, agenda.therapists[0], agenda.type, start, CONTACT, now=BEFORE)
        assert exc.value.code == "hueco"


# --- API pública ---


def _request(a: Agenda, start: datetime | None = None, http: Client | None = None, **kw: Any) -> Any:
    body = {
        "terapeuta": a.therapists[0].pk,
        "tipo": a.type.pk,
        "inicio": (start or future_monday()).isoformat(),
        **CONTACT,
        **kw,
    }
    return post(http or Client(), "/api/public/v1/consultorio-prueba/solicitudes", body)


def test_public_page_is_off_until_the_org_picks_an_address(agenda: Agenda) -> None:
    assert Client().get("/api/public/v1/consultorio-prueba").status_code == 404
    agenda.org.booking_slug = "consultorio-prueba"
    agenda.org.save()
    assert Client().get("/api/public/v1/consultorio-prueba").status_code == 200


def test_public_page_shows_only_bookable_types_and_no_patients(open_agenda: Agenda) -> None:
    page = Client().get("/api/public/v1/consultorio-prueba").json()
    assert [t["nombre"] for t in page["tipos"]] == ["Sesión"]  # "En línea" no se ofrece al público
    assert {t["id"] for t in page["terapeutas"]} == {u.pk for u in open_agenda.therapists}
    assert "Prueba López" not in str(page)  # el apellido: "Ana" sale en nombres de Faker (Anabel)


def test_public_slots(open_agenda: Agenda) -> None:
    monday = future_monday().date()
    url = "/api/public/v1/consultorio-prueba/huecos"
    query = (
        f"terapeuta={open_agenda.therapists[0].pk}&tipo={open_agenda.type.pk}&desde={monday}&hasta={monday}"
    )
    slots = Client().get(f"{url}?{query}").json()
    assert len(slots) == 23
    too_long = query.replace(f"hasta={monday}", f"hasta={monday + timedelta(days=31)}")
    assert Client().get(f"{url}?{too_long}").status_code == 400
    hidden = query.replace(f"tipo={open_agenda.type.pk}", f"tipo={open_agenda.online.pk}")
    assert Client().get(f"{url}?{hidden}").status_code == 404


def test_public_request_is_stored_encrypted_and_audited_without_contact(open_agenda: Agenda) -> None:
    response = _request(open_agenda)
    assert response.status_code == 201
    pending = BookingRequest.unscoped.get()
    assert pending.status == BookingRequest.Status.PENDIENTE
    assert pending.end - pending.start == timedelta(minutes=50)
    for secret in ("Canario", "lucia@example.com", "5512345678"):
        assert database_contains(secret) == []  # prueba canario: el contacto va cifrado
    event = AuditEvent.objects.get(action="agenda.solicitud")
    assert event.organization_id == open_agenda.org.pk and "Canario" not in str(event.data)
    taken = _request(open_agenda)
    assert (taken.status_code, taken.json()["code"]) == (409, "hueco")


def test_public_request_validates_contact(open_agenda: Agenda) -> None:
    assert _request(open_agenda, email="no-es-correo").status_code == 400
    assert _request(open_agenda, nombres="  ").status_code == 400


def test_public_requests_are_throttled(open_agenda: Agenda) -> None:
    codes = [_request(open_agenda, start=future_monday() + timedelta(days=i)).status_code for i in range(12)]
    assert codes.count(201) == 10 and codes[-1] == 429


# --- Aprobar y rechazar ---


def _pending(a: Agenda, therapist: User | None = None) -> BookingRequest:
    who = therapist or a.therapists[0]
    return request_booking(a.org, who, a.type, future_monday(), CONTACT)


def test_reception_lists_pending_with_contact_and_therapists_only_theirs(
    open_agenda: Agenda, login_as: Callable[[User], Client], make_member: Callable[..., User]
) -> None:
    mine = _pending(open_agenda)
    _pending(open_agenda, open_agenda.therapists[1])
    reception = login_as(make_member(open_agenda.org, Role.RECEPCIONISTA))
    listed = reception.get("/api/agenda/solicitudes").json()
    assert len(listed) == 2 and listed[0]["contacto"]["apellidos"] == "Canario Ruiz"
    event = AuditEvent.objects.get(action="agenda.solicitudes_listar")  # regla 5: quién vio los contactos
    assert event.data == {"resultados": 2, "solicitudes": [r["uid"] for r in listed]}
    assert "Canario" not in str(event.data)
    therapist = login_as(open_agenda.therapists[0]).get("/api/agenda/solicitudes").json()
    assert [r["uid"] for r in therapist] == [str(mine.uid)]


def test_approve_books_a_confirmed_appointment_and_forgets_the_contact(
    open_agenda: Agenda, login_as: Callable[[User], Client]
) -> None:
    pending = _pending(open_agenda)
    admin = login_as(open_agenda.admin)
    body = {"paciente": open_agenda.patient.pk, "sala": open_agenda.rooms[0].pk}
    response = post(admin, f"/api/agenda/solicitudes/{pending.uid}/aprobar", body)
    assert response.status_code == 200
    appt = Appointment.unscoped.get()
    assert (appt.status, appt.start, appt.patient_id) == ("confirmada", pending.start, open_agenda.patient.pk)
    pending.refresh_from_db()
    assert (pending.status, pending.appointment_id, pending.contact_env) == ("aprobada", appt.pk, None)
    assert AuditEvent.objects.filter(action="agenda.solicitud_aprobar").exists()
    again = post(admin, f"/api/agenda/solicitudes/{pending.uid}/aprobar", body)
    assert (again.status_code, again.json()["code"]) == (409, "solicitud")


def test_approve_reports_a_clash_and_keeps_the_request(
    open_agenda: Agenda, login_as: Callable[[User], Client]
) -> None:
    pending = _pending(open_agenda)
    book(open_agenda.org, **book_kwargs(open_agenda, start=pending.start, room=open_agenda.rooms[1]))
    body = {"paciente": open_agenda.patient.pk, "sala": open_agenda.rooms[0].pk}
    response = post(login_as(open_agenda.admin), f"/api/agenda/solicitudes/{pending.uid}/aprobar", body)
    assert (response.status_code, response.json()["code"]) == (409, "terapeuta")
    pending.refresh_from_db()
    assert pending.status == BookingRequest.Status.PENDIENTE


def test_reject_forgets_the_contact(open_agenda: Agenda, login_as: Callable[[User], Client]) -> None:
    pending = _pending(open_agenda)
    other = login_as(open_agenda.therapists[1])
    assert post(other, f"/api/agenda/solicitudes/{pending.uid}/rechazar").status_code == 404
    response = post(login_as(open_agenda.therapists[0]), f"/api/agenda/solicitudes/{pending.uid}/rechazar")
    assert response.status_code == 200
    pending.refresh_from_db()
    assert (pending.status, pending.contact_env) == ("rechazada", None)
    monday = pending.start.astimezone(TZ).date()
    slots = free_slots(open_agenda.org, open_agenda.therapists[0].pk, open_agenda.type, monday, monday)
    assert pending.start in slots


# --- Configuración ---


def test_admin_sets_a_unique_valid_address(
    open_agenda: Agenda, login_as: Callable[[User], Client], make_org: Callable[..., Any]
) -> None:
    admin = login_as(open_agenda.admin)
    assert post(admin, "/api/org", {"reservas": "Con Espacios"}, method="patch").status_code == 400
    make_org(booking_slug="ocupada")
    taken = post(admin, "/api/org", {"reservas": "ocupada"}, method="patch")
    assert (taken.status_code, taken.json()["code"]) == (409, "reservas")
    assert post(admin, "/api/org", {"reservas": "mi-consultorio"}, method="patch").json()["reservas"] == (
        "mi-consultorio"
    )
    assert post(admin, "/api/org", {"reservas": ""}, method="patch").json()["reservas"] == ""


def test_types_expose_the_online_booking_flag(
    open_agenda: Agenda, login_as: Callable[[User], Client]
) -> None:
    admin = login_as(open_agenda.admin)
    listed = {t["nombre"]: t["reservable"] for t in admin.get("/api/agenda/tipos").json()}
    assert listed == {"Sesión": True, "En línea": False}
    post(admin, f"/api/agenda/tipos/{open_agenda.online.pk}", {"reservable": True}, method="patch")
    open_agenda.online.refresh_from_db()
    assert open_agenda.online.online_booking


def test_public_host_lets_the_booking_page_through(open_agenda: Agenda, settings: Any) -> None:
    settings.PUBLIC_HOST = "citas.example.com"
    settings.ALLOWED_HOSTS = ["citas.example.com"]
    http = Client(HTTP_HOST="citas.example.com")
    assert http.get("/api/public/v1/consultorio-prueba").status_code == 200
    assert http.get("/r/mi-consultorio").status_code == 200
    assert http.get("/r/mi-consultorio/cita").status_code == 200  # su cita con folio (10b)
    assert http.get("/api/pacientes").status_code == 404
