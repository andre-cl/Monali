"""Feed iCal privado: valida como RFC 5545, solo iniciales, token revocable."""

from collections.abc import Callable
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from django.test import Client
from icalendar import Calendar

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.orgs.models import Role
from apps.scheduling.services import book
from tests.conftest import post
from tests.scheduling.conftest import Agenda, book_kwargs

pytestmark = pytest.mark.django_db


def test_feed_is_valid_has_only_initials_and_can_be_revoked(
    agenda: Agenda, login_as: Callable[[User], Client]
) -> None:
    therapist = agenda.therapists[0]
    tz = ZoneInfo(agenda.org.time_zone)
    soon = datetime(datetime.now(tz).year + 1, 1, 5, 10, tzinfo=tz)  # dentro de la ventana del feed
    book(agenda.org, **book_kwargs(agenda, start=soon))
    me = login_as(therapist)
    url = post(me, "/api/agenda/ical").json()["url"]
    assert url.startswith("http://testserver/api/agenda/ical/") and url.endswith(".ics")
    path = url.removeprefix("http://testserver")
    response = Client().get(path)  # sin sesión: así lo pide Google o Apple
    assert response["Content-Type"].startswith("text/calendar")
    cal = Calendar.from_ical(response.content)
    assert (str(cal["VERSION"]), bool(cal.get("PRODID"))) == ("2.0", True)
    events = cal.walk("VEVENT")
    assert len(events) == 1
    event = events[0]
    for prop in ("UID", "DTSTAMP", "DTSTART", "DTEND", "SUMMARY", "STATUS"):
        assert prop in event, prop
    assert str(event["SUMMARY"]) == "Cita · A. P. · Sesión"  # iniciales, nada más del paciente
    assert b"Ana" not in response.content and b"Prueba" not in response.content
    assert str(event["LOCATION"]) == "Centro · Sala 0"
    assert AuditEvent.objects.filter(action="agenda.ical").exists()
    # Un token nuevo invalida el anterior; revocar deja sin feed.
    new_url = post(me, "/api/agenda/ical").json()["url"]
    assert Client().get(path).status_code == 404
    assert post(me, "/api/agenda/ical", None, "delete").status_code == 200
    assert Client().get(new_url.removeprefix("http://testserver")).status_code == 404


def test_receptionist_has_no_feed(
    agenda: Agenda, login_as: Callable[[User], Client], make_member: Callable[..., User]
) -> None:
    receptionist = login_as(make_member(agenda.org, Role.RECEPCIONISTA))
    assert post(receptionist, "/api/agenda/ical").json()["code"] == "terapeuta_invalido"
    assert Client().get("/api/agenda/ical/no-existe.ics").status_code == 404
