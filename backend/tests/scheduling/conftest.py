"""Una clínica con agenda lista: salas, terapeutas con horario, un tipo de cita y pacientes."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from django.core.cache import cache
from django.utils import timezone

from apps.accounts.models import User
from apps.orgs.models import Location, Organization, Role, Room
from apps.patients.models import Patient
from apps.patients.services import set_data
from apps.scheduling.models import AppointmentType, AvailabilityRule

TZ = ZoneInfo("America/Mexico_City")


def local(day: int, hour: int, minute: int = 0) -> datetime:
    """Hora local de la clínica en la semana del lunes 2 de noviembre de 2026 (día 0 = lunes)."""
    return datetime(2026, 11, 2 + day, hour, minute, tzinfo=TZ)


@dataclass
class Agenda:
    org: Organization
    rooms: list[Room]
    therapists: list[User]
    type: AppointmentType
    online: AppointmentType
    patient: Patient
    admin: User
    make_patient: Callable[[str], Patient]


def open_all_week(org: Organization, therapist: User, start: time = time(8), end: time = time(20)) -> None:
    for weekday in range(7):
        AvailabilityRule.unscoped.create(
            organization=org, therapist=therapist, weekday=weekday, start_time=start, end_time=end
        )


def make_agenda(org: Organization, make_member: Callable[..., User], therapists: int = 2) -> Agenda:
    location = Location.unscoped.create(organization=org, name="Centro")
    rooms = [Room.unscoped.create(organization=org, location=location, name=f"Sala {i}") for i in range(3)]
    people = [make_member(org, Role.TERAPEUTA) for _i in range(therapists)]
    for person in people:
        open_all_week(org, person)
    kind = AppointmentType.unscoped.create(
        organization=org, name="Sesión", duration_minutes=50, price=Decimal("800"), color="#3366AA"
    )
    online = AppointmentType.unscoped.create(
        organization=org,
        name="En línea",
        duration_minutes=50,
        price=Decimal("700"),
        color="#33AA66",
        modality=AppointmentType.Modality.EN_LINEA,
    )

    def make_patient(name: str = "Ana") -> Patient:
        p = Patient(organization=org)
        set_data(p, {"nombres": name, "apellidos": "Prueba López"})
        p.save()
        return p

    return Agenda(
        org, rooms, people, kind, online, make_patient("Ana"), make_member(org, Role.ADMIN), make_patient
    )


@pytest.fixture
def agenda(make_org: Callable[..., Organization], make_member: Callable[..., User]) -> Agenda:
    return make_agenda(make_org(mode=Organization.Mode.MULTI), make_member)


def book_kwargs(a: Agenda, **kw: Any) -> dict[str, Any]:
    defaults: dict[str, Any] = {
        "therapist": a.therapists[0],
        "patient": a.patient,
        "type": a.type,
        "room": a.rooms[0],
        "start": local(0, 10),
        "created_by": a.admin,
    }
    return {**defaults, **kw}


CONTACT = {
    "nombres": "Lucía",
    "apellidos": "Canario Ruiz",
    "email": "lucia@example.com",
    "telefono": "5512345678",
}


@pytest.fixture(autouse=True)
def _fresh_throttle(django_db_blocker: Any) -> None:
    # La caché vive en la base; corre antes de que las pruebas transaccionales abran la suya.
    with django_db_blocker.unblock():
        cache.clear()


@pytest.fixture
def open_agenda(agenda: Agenda) -> Agenda:
    agenda.org.booking_slug = "consultorio-prueba"
    agenda.org.save()
    agenda.type.online_booking = True
    agenda.type.save()
    return agenda


def future_monday() -> datetime:
    """Un lunes a las 10:00 local, al menos una semana adelante: la API pública usa el reloj real."""
    today = timezone.now().astimezone(TZ).date() + timedelta(days=7)
    monday = today + timedelta(days=(7 - today.weekday()) % 7)
    return datetime(monday.year, monday.month, monday.day, 10, tzinfo=TZ)
