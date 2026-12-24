"""Citas recurrentes con RRULE, en hora local (puerta de salida: cambio de horario)."""

from collections.abc import Callable
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from django.test import Client

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.scheduling.models import Appointment, AvailabilityException
from apps.scheduling.services import SeriesError, book_series
from tests.conftest import post
from tests.scheduling.conftest import Agenda, book_kwargs

pytestmark = pytest.mark.django_db

LA = ZoneInfo("America/Los_Angeles")


def _series(agenda: Agenda, start: datetime, rule: str) -> list[Appointment]:
    kwargs = book_kwargs(agenda, start=start)
    return book_series(agenda.org, rule, **kwargs)


@pytest.mark.parametrize(
    ("first", "utc_hours"),
    [
        (datetime(2026, 2, 24, 10), {18, 17}),  # cruza el 8 de marzo (PST -> PDT)
        (datetime(2026, 10, 20, 10), {17, 18}),  # cruza el 1 de noviembre (PDT -> PST)
    ],
    ids=["marzo", "noviembre"],
)
def test_weekly_series_keeps_local_time_across_dst(
    agenda: Agenda, first: datetime, utc_hours: set[int]
) -> None:
    agenda.org.time_zone = "America/Los_Angeles"
    agenda.org.save()
    appts = _series(agenda, first.replace(tzinfo=LA), "FREQ=WEEKLY;COUNT=4")
    assert len(appts) == 4
    assert {a.start.astimezone(LA).hour for a in appts} == {10}  # siempre 10:00 en Los Ángeles
    assert {a.start.astimezone(ZoneInfo("UTC")).hour for a in appts} == utc_hours  # el UTC sí cambia
    assert len({a.series_id for a in appts}) == 1


def test_nonexistent_local_time_is_rejected(agenda: Agenda) -> None:
    agenda.org.time_zone = "America/Los_Angeles"
    agenda.org.save()
    AvailabilityException.unscoped.create(
        organization=agenda.org,
        therapist=agenda.therapists[0],
        start=datetime(2026, 3, 6, tzinfo=LA),
        end=datetime(2026, 3, 10, tzinfo=LA),
        kind="extra",
    )
    with pytest.raises(SeriesError) as caught:
        _series(agenda, datetime(2026, 3, 7, 2, 30, tzinfo=LA), "FREQ=DAILY;COUNT=3")
    assert caught.value.problems == [("2026-03-08", "hora_inexistente")]
    assert not Appointment.unscoped.exists()  # todo o nada


def test_all_or_nothing_with_every_conflict_listed(agenda: Agenda) -> None:
    tz = ZoneInfo(agenda.org.time_zone)
    blocker = book_kwargs(agenda, start=datetime(2026, 11, 16, 10, tzinfo=tz))
    from apps.scheduling.services import book

    book(agenda.org, **blocker)
    with pytest.raises(SeriesError) as caught:
        _series(agenda, datetime(2026, 11, 2, 10, tzinfo=tz), "FREQ=WEEKLY;COUNT=3")
    assert caught.value.problems == [("2026-11-16", "consultorio")]
    assert Appointment.unscoped.count() == 1


@pytest.mark.parametrize(
    "rule",
    [
        "FREQ=WEEKLY",  # sin fin
        "FREQ=HOURLY;COUNT=3",
        "FREQ=WEEKLY;COUNT=60",  # más de 52
        "FREQ=WEEKLY;COUNT=3;BYSETPOS=1",  # parte no permitida
        "FREQ=WEEKLY;UNTIL=nada",
        "basura",
    ],
)
def test_invalid_rules(agenda: Agenda, rule: str) -> None:
    with pytest.raises(SeriesError) as caught:
        _series(agenda, datetime(2026, 11, 2, 10, tzinfo=ZoneInfo(agenda.org.time_zone)), rule)
    assert caught.value.problems == [("", "regla")]


def test_series_api_and_cancel_future(agenda: Agenda, login_as: Callable[[User], Client]) -> None:
    admin = login_as(agenda.admin)
    body = {
        "terapeuta": agenda.therapists[0].pk,
        "paciente": agenda.patient.pk,
        "tipo": agenda.type.pk,
        "sala": agenda.rooms[0].pk,
        "inicio": "2030-11-04T10:00",
        "repetir": "FREQ=WEEKLY;BYDAY=MO;UNTIL=20301125T235959",
    }
    created = post(admin, "/api/agenda/series", body).json()
    assert len(created["citas"]) == 4
    assert {c["serie"] for c in created["citas"]} == {created["serie"]}  # para cancelar desde una cita
    bad = post(admin, "/api/agenda/series", {**body, "repetir": "FREQ=WEEKLY"})
    assert (bad.status_code, bad.json()["code"], bad.json()["fechas"]) == (400, "regla", [])
    conflict = post(admin, "/api/agenda/series", {**body, "terapeuta": agenda.therapists[1].pk})
    assert conflict.status_code == 409 and len(conflict.json()["fechas"]) == 4
    cancelled = post(admin, f"/api/agenda/series/{created['serie']}", {"estado": "cancelada"}, "patch").json()
    assert cancelled == {"canceladas": 4}
    assert not Appointment.unscoped.exclude(status="cancelada").exists()
    assert AuditEvent.objects.filter(action="agenda.serie").count() == 1
