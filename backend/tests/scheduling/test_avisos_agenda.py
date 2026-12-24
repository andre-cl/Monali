"""Los cambios de la agenda disparan avisos (fase 10e). Se espían las llamadas a `notify`:
la cola ya tiene sus pruebas en tests/notifications/test_avisos.py."""

from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from django.utils import timezone
from django.utils.formats import date_format

from apps.orgs.scope import activate
from apps.patients.services import set_data
from apps.scheduling import services
from apps.scheduling.models import Appointment, AppointmentSeries, BookingRequest
from tests.scheduling.conftest import CONTACT, Agenda, book_kwargs, future_monday

pytestmark = pytest.mark.django_db

EMAIL = "lucia@example.com"


class Avisos(list[tuple[str, str, dict[str, str], str]]):
    datos: list[dict[str, str] | None]


@pytest.fixture
def avisos(monkeypatch: pytest.MonkeyPatch) -> Avisos:
    calls = Avisos()
    calls.datos = []  # aparte: las tuplas de arriba ya las comparan las demás pruebas

    def spy(
        org: Any, evento: str, contacto: dict[str, str], *, ref: str = "", datos: dict[str, str] | None = None
    ) -> None:
        calls.append((org.pk, evento, contacto, ref))
        calls.datos.append(datos)

    monkeypatch.setattr(services, "notify", spy)
    return calls


def solicitud(a: Agenda) -> BookingRequest:
    return services.request_booking(a.org, a.therapists[0], a.type, future_monday(), CONTACT, code="ABC123")


def test_solicitar_avisa_al_contacto_con_el_folio(agenda: Agenda, avisos: list[Any]) -> None:
    req = solicitud(agenda)
    assert avisos == [(agenda.org.pk, "solicitud_recibida", CONTACT, req.folio)]


def test_aprobar_avisa_con_el_contacto_de_la_solicitud(agenda: Agenda, avisos: list[Any]) -> None:
    req = solicitud(agenda)
    avisos.clear()
    services.approve(req, patient=agenda.patient, room=agenda.rooms[0], by=agenda.admin)
    # El contacto se lee antes de cerrar la solicitud: _close lo borra.
    assert [a[1] for a in avisos] == ["aprobada"]
    assert avisos[0][2] == CONTACT


def test_rechazar_avisa_al_contacto(agenda: Agenda, avisos: list[Any]) -> None:
    req = solicitud(agenda)
    avisos.clear()
    services.reject(req)
    assert [a[1] for a in avisos] == ["rechazada"]
    assert avisos[0][2] == CONTACT


def test_cancelar_una_cita_avisa_al_paciente(agenda: Agenda, avisos: list[Any]) -> None:
    set_data(agenda.patient, {"nombres": "Ana", "email": EMAIL})
    agenda.patient.save()
    appt = services.book(agenda.org, **book_kwargs(agenda, start=future_monday()))
    avisos.clear()
    services.change(appt, status=Appointment.Status.CANCELADA)
    assert [a[1] for a in avisos] == ["cancelada"]
    assert avisos[0][2] == {"nombres": "Ana", "email": EMAIL}
    assert avisos[0][3] == str(appt.uid)


def test_el_aviso_de_una_cita_lleva_fecha_hora_terapeuta_y_sala(agenda: Agenda, avisos: Avisos) -> None:
    agenda.rooms[0].location.address = "Calle Falsa 123"
    agenda.rooms[0].location.save()
    appt = services.book(agenda.org, **book_kwargs(agenda, start=future_monday()))
    services.change(appt, status=Appointment.Status.CANCELADA)
    local = timezone.localtime(appt.start, ZoneInfo(agenda.org.time_zone))
    assert avisos.datos[-1] == {
        "fecha": date_format(local, "DATE_FORMAT"),
        "hora": local.strftime("%H:%M"),
        "terapeuta": agenda.therapists[0].full_name,
        "sala": "Sala 0",
        "direccion": "Calle Falsa 123",
    }


def test_la_solicitud_avisa_con_fecha_y_terapeuta_sin_sala(agenda: Agenda, avisos: Avisos) -> None:
    solicitud(agenda)
    datos = avisos.datos[-1]
    assert datos is not None
    assert datos["terapeuta"] == agenda.therapists[0].full_name
    assert datos["fecha"] and datos["hora"]
    assert datos["sala"] == "" and datos["direccion"] == ""


def test_cancelar_dos_veces_avisa_una_sola(agenda: Agenda, avisos: list[Any]) -> None:
    appt = services.book(agenda.org, **book_kwargs(agenda, start=future_monday()))
    services.change(appt, status=Appointment.Status.CANCELADA)
    avisos.clear()
    services.change(appt, status=Appointment.Status.CANCELADA)
    assert avisos == []


def test_reprogramar_avisa_y_no_avisa_si_la_hora_no_cambia(agenda: Agenda, avisos: list[Any]) -> None:
    appt = services.book(agenda.org, **book_kwargs(agenda, start=future_monday()))
    avisos.clear()
    services.change(appt, start=future_monday().replace(hour=12))
    services.change(appt, start=future_monday().replace(hour=12))
    assert [a[1] for a in avisos] == ["reprogramada"]


def test_completar_una_cita_no_avisa(agenda: Agenda, avisos: list[Any]) -> None:
    appt = services.book(agenda.org, **book_kwargs(agenda, start=future_monday()))
    avisos.clear()
    services.change(appt, status=Appointment.Status.COMPLETADA)
    assert avisos == []


def test_cancelar_una_solicitud_pendiente_no_avisa(agenda: Agenda, avisos: list[Any]) -> None:
    req = solicitud(agenda)
    avisos.clear()
    services.patient_cancel(req)
    assert avisos == []


@pytest.fixture
def org_activa(agenda: Agenda) -> Iterator[None]:
    """Las series se consultan con el alcance de la organización, como en una petición."""
    with activate(agenda.org.pk):
        yield


def _serie(a: Agenda, rule: str = "FREQ=WEEKLY;COUNT=3") -> AppointmentSeries:
    appts = services.book_series(a.org, rule, **book_kwargs(a, start=future_monday()))
    series = appts[0].series
    assert series is not None
    return series


def test_cancelar_una_serie_avisa_una_sola_vez(agenda: Agenda, avisos: list[Any], org_activa: None) -> None:
    set_data(agenda.patient, {"nombres": "Ana", "email": EMAIL})
    agenda.patient.save()
    series = _serie(agenda)
    avisos.clear()
    assert services.cancel_series(series, after=timezone.now()) == 3
    assert [a[1] for a in avisos] == ["serie_cancelada"]
    assert avisos[0][2] == {"nombres": "Ana", "email": EMAIL}
    assert avisos[0][3] == str(series.uid)


def test_serie_sin_citas_por_cancelar_no_avisa(agenda: Agenda, avisos: list[Any], org_activa: None) -> None:
    series = _serie(agenda)
    avisos.clear()
    assert services.cancel_series(series, after=datetime(2100, 1, 1, tzinfo=UTC)) == 0
    assert avisos == []


def test_cancelar_la_serie_dos_veces_avisa_una_vez(
    agenda: Agenda, avisos: list[Any], org_activa: None
) -> None:
    series = _serie(agenda)
    services.cancel_series(series, after=timezone.now())
    assert len(avisos) == 1
    avisos.clear()
    services.cancel_series(series, after=timezone.now())
    assert avisos == []
