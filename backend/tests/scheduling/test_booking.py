"""Reglas de reserva: disponibilidad, descanso y choques (la base también los impide)."""

import contextlib
from datetime import timedelta

import pytest
from django.db import IntegrityError, transaction
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from apps.orgs.models import Membership, Role
from apps.scheduling.models import Appointment, AppointmentType, AvailabilityException
from apps.scheduling.services import BookingError, book, change, free_slots
from tests.scheduling.conftest import Agenda, book_kwargs, local

pytestmark = pytest.mark.django_db


def _code(agenda: Agenda, **kw: object) -> str:
    with pytest.raises(BookingError) as caught:
        book(agenda.org, **book_kwargs(agenda, **kw))
    return caught.value.code


def test_books_with_duration_of_the_type(agenda: Agenda) -> None:
    appt = book(agenda.org, **book_kwargs(agenda))
    assert appt.end - appt.start == timedelta(minutes=50)
    assert appt.status == Appointment.Status.SOLICITADA


def test_outside_availability_is_always_rejected(agenda: Agenda) -> None:
    assert _code(agenda, start=local(0, 7, 30)) == "fuera_de_horario"  # antes de las 8
    assert _code(agenda, start=local(0, 19, 30)) == "fuera_de_horario"  # termina después de las 20
    assert _code(agenda, start=local(0, 23, 30)) == "fuera_de_horario"  # cruza la medianoche


def test_exceptions_block_or_open_time(agenda: Agenda) -> None:
    therapist = agenda.therapists[0]
    AvailabilityException.unscoped.create(
        organization=agenda.org, therapist=therapist, start=local(1, 0), end=local(2, 0), kind="bloqueo"
    )
    assert _code(agenda, start=local(1, 10)) == "fuera_de_horario"  # vacaciones
    assert _code(agenda, start=local(2, 21)) == "fuera_de_horario"
    AvailabilityException.unscoped.create(
        organization=agenda.org, therapist=therapist, start=local(2, 20), end=local(2, 22), kind="extra"
    )
    assert book(agenda.org, **book_kwargs(agenda, start=local(2, 21))).pk  # horario extra


def test_holidays_close_the_day_unless_the_therapist_works_them(agenda: Agenda) -> None:
    holiday = local(14, 10)  # lunes 16 de noviembre de 2026, Revolución Mexicana
    assert book(agenda.org, **book_kwargs(agenda, start=holiday)).pk  # por omisión sí trabaja
    therapist = agenda.therapists[1]
    Membership.unscoped.filter(user=therapist).update(works_holidays=False)
    other = {"therapist": therapist, "room": agenda.rooms[1], "start": holiday}
    assert _code(agenda, **other) == "fuera_de_horario"
    day, before = holiday.date(), holiday.date() - timedelta(days=1)
    assert free_slots(agenda.org, therapist.pk, agenda.type, day, day, now=local(0, 0)) == []
    assert free_slots(agenda.org, therapist.pk, agenda.type, before, before, now=local(0, 0))
    AvailabilityException.unscoped.create(
        organization=agenda.org, therapist=therapist, start=local(14, 9), end=local(14, 12), kind="extra"
    )
    assert book(agenda.org, **book_kwargs(agenda, **other)).pk  # un horario extra abre el festivo


def test_rules_use_the_organization_time_zone(agenda: Agenda) -> None:
    agenda.org.time_zone = "America/Tijuana"  # 2 h menos que Ciudad de México en noviembre
    agenda.org.save()
    # 9:00 en CDMX son 7:00 en Tijuana: fuera del horario de 8 a 20 de la clínica.
    assert _code(agenda, start=local(0, 9)) == "fuera_de_horario"
    assert book(agenda.org, **book_kwargs(agenda, start=local(0, 11))).pk


def test_room_and_therapist_conflicts(agenda: Agenda) -> None:
    book(agenda.org, **book_kwargs(agenda))
    other = agenda.therapists[1]
    assert _code(agenda, therapist=other, start=local(0, 10, 30)) == "consultorio"
    assert _code(agenda, room=agenda.rooms[1], start=local(0, 10, 30)) == "terapeuta"
    assert book(agenda.org, **book_kwargs(agenda, start=local(0, 10, 50))).pk  # pegada: sí


def test_buffer_between_appointments(agenda: Agenda) -> None:
    Membership.unscoped.filter(user=agenda.therapists[0]).update(buffer_minutes=10)
    book(agenda.org, **book_kwargs(agenda))
    assert _code(agenda, start=local(0, 10, 55)) == "descanso"
    assert _code(agenda, start=local(0, 9, 5)) == "descanso"  # termina 9:55, la otra empieza 10:00
    assert book(agenda.org, **book_kwargs(agenda, start=local(0, 11))).pk


def test_cancelled_frees_the_slot_and_reactivating_checks_again(agenda: Agenda) -> None:
    first = book(agenda.org, **book_kwargs(agenda))
    change(first, status=Appointment.Status.CANCELADA)
    second = book(agenda.org, **book_kwargs(agenda))
    with pytest.raises(BookingError, match="consultorio"):
        change(first, status=Appointment.Status.CONFIRMADA)
    change(second, start=local(0, 12))
    change(first, status=Appointment.Status.CONFIRMADA)
    assert Appointment.unscoped.get(pk=first.pk).status == "confirmada"


def test_room_rules_by_modality_and_who_can_be_booked(agenda: Agenda) -> None:
    assert _code(agenda, room=None) == "sala"
    assert _code(agenda, type=agenda.online) == "sala"  # en línea no lleva sala
    assert book(agenda.org, **book_kwargs(agenda, type=agenda.online, room=None)).room is None
    # Un servicio en ambas modalidades: con sala es presencial, sin sala es en línea.
    AppointmentType.unscoped.filter(pk=agenda.type.pk).update(modality=AppointmentType.Modality.AMBAS)
    agenda.type.refresh_from_db()
    assert book(agenda.org, **book_kwargs(agenda, start=local(1, 10))).room == agenda.rooms[0]
    assert book(agenda.org, **book_kwargs(agenda, start=local(1, 12), room=None)).room is None
    assert _code(agenda, therapist=agenda.admin) == "fuera_de_horario"  # admin sí atiende, pero sin horario
    receptionist = Membership.unscoped.filter(role=Role.ADMIN).get().user
    Membership.unscoped.filter(user=receptionist).update(role=Role.RECEPCIONISTA)
    assert _code(agenda, therapist=receptionist) == "terapeuta_invalido"


def test_database_rejects_overlaps_even_skipping_book(agenda: Agenda) -> None:
    """La garantía real contra carreras: la base (EXCLUDE en PostgreSQL, trigger en SQLite)."""
    appt = book(agenda.org, **book_kwargs(agenda))
    fields = {
        "organization": agenda.org,
        "patient": agenda.patient,
        "type": agenda.type,
        "created_by": agenda.admin,
        "start": appt.start + timedelta(minutes=10),
        "end": appt.end + timedelta(minutes=10),
    }
    with pytest.raises(IntegrityError), transaction.atomic():  # misma sala, otro terapeuta
        Appointment.unscoped.create(therapist=agenda.therapists[1], room=agenda.rooms[0], **fields)
    with pytest.raises(IntegrityError), transaction.atomic():  # mismo terapeuta, otra sala
        Appointment.unscoped.create(therapist=agenda.therapists[0], room=agenda.rooms[1], **fields)
    later = book(agenda.org, **book_kwargs(agenda, start=local(0, 12)))
    with pytest.raises(IntegrityError), transaction.atomic():  # al editar también
        Appointment.unscoped.filter(pk=later.pk).update(start=fields["start"], end=fields["end"])
    with pytest.raises(IntegrityError), transaction.atomic():
        Appointment.unscoped.filter(pk=later.pk).update(end=later.start)  # fin <= inicio
    Appointment.unscoped.create(
        therapist=agenda.therapists[1], room=agenda.rooms[0], status="cancelada", **fields
    )  # las canceladas no cuentan


SLOT = st.tuples(
    st.integers(0, 2),  # sala
    st.integers(0, 1),  # terapeuta
    st.integers(0, 6),  # día
    st.integers(8 * 4, 19 * 4),  # inicio en cuartos de hora
)


@settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(slots=st.lists(SLOT, min_size=1, max_size=25))
def test_property_no_two_active_appointments_overlap(agenda: Agenda, slots: list[tuple[int, ...]]) -> None:
    """Puerta de salida: con reservas al azar, nunca dos citas en la misma sala (ni del mismo
    terapeuta) a la misma hora."""
    with transaction.atomic():
        for room, therapist, day, quarter in slots:
            with contextlib.suppress(BookingError):
                book(
                    agenda.org,
                    **book_kwargs(
                        agenda,
                        room=agenda.rooms[room],
                        therapist=agenda.therapists[therapist],
                        start=local(day, quarter // 4, (quarter % 4) * 15),
                    ),
                )
        active = list(Appointment.unscoped.exclude(status="cancelada"))
        for i, a in enumerate(active):
            for b in active[i + 1 :]:
                overlap = a.start < b.end and b.start < a.end
                assert not (overlap and (a.room_id == b.room_id or a.therapist_id == b.therapist_id))
        transaction.set_rollback(True)


def test_when_the_database_catches_the_race_the_api_code_is_the_same(
    agenda: Agenda, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si dos reservas pasan la revisión al mismo tiempo, la base rechaza la segunda y el
    cliente recibe el mismo 409 que si la revisión la hubiera visto."""
    book(agenda.org, **book_kwargs(agenda))
    monkeypatch.setattr("apps.scheduling.services._check", lambda appt: None)  # como en la carrera
    assert _code(agenda, therapist=agenda.therapists[1]) == "consultorio"
    assert _code(agenda, room=agenda.rooms[1]) == "terapeuta"
