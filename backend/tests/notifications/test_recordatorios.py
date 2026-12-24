"""Recordatorio 24 h (fase 10e): un barrido que avisa de las citas confirmadas que empiezan en
unas 24 h. Idempotente: cada cita avisa una sola vez, aunque el barrido corra cada 15 min."""

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.notifications import services
from apps.notifications.models import Delivery
from apps.patients.services import set_data
from apps.scheduling import services as agenda_services
from apps.scheduling.models import Appointment
from tests.scheduling.conftest import Agenda, agenda, book_kwargs, local  # noqa: F401  (fixture)

pytestmark = pytest.mark.django_db

EMAIL = "paciente-sintetico@ejemplo.mx"
AHORA = local(0, 10) - timedelta(hours=24)  # la cita de las 10:00 empieza dentro de 24 h


@pytest.fixture
def con_correo(agenda: Agenda) -> Agenda:  # noqa: F811  # el fixture importado arriba
    set_data(agenda.patient, {"nombres": "Ana", "email": EMAIL})
    return agenda


def cita(a: Agenda, status: str = Appointment.Status.CONFIRMADA, hora: int = 10) -> Appointment:
    return agenda_services.book(a.org, **book_kwargs(a, start=local(0, hora), status=status))


def test_avisa_la_cita_que_empieza_en_unas_24_horas(con_correo: Agenda) -> None:
    appt = cita(con_correo)
    assert services.recordar_citas(con_correo.org, AHORA) == 1
    delivery = Delivery.unscoped.get()
    assert delivery.evento == "recordatorio_24h"
    assert delivery.referencia == f"{appt.uid}:{int(appt.start.timestamp())}"


def test_una_cita_avisa_una_sola_vez(con_correo: Agenda) -> None:
    cita(con_correo)
    services.recordar_citas(con_correo.org, AHORA)
    assert services.recordar_citas(con_correo.org, AHORA + timedelta(minutes=15)) == 0
    assert Delivery.unscoped.count() == 1


def test_una_cita_reprogramada_dentro_de_la_ventana_avisa_de_nuevo(con_correo: Agenda) -> None:
    """Quien recibió el aviso de las 10:00 necesita saber que ahora es a las 10:30."""
    appt = cita(con_correo)
    services.recordar_citas(con_correo.org, AHORA)
    media_hora = timedelta(minutes=30)
    appt.start, appt.end = appt.start + media_hora, appt.end + media_hora
    appt.save(update_fields=["start", "end"])
    assert services.recordar_citas(con_correo.org, AHORA + timedelta(minutes=15)) == 1
    assert Delivery.unscoped.count() == 2


@pytest.mark.parametrize("desfase", [timedelta(hours=-3), timedelta(hours=3)])
def test_fuera_de_la_ventana_no_avisa(con_correo: Agenda, desfase: timedelta) -> None:
    cita(con_correo)
    assert services.recordar_citas(con_correo.org, AHORA + desfase) == 0
    assert Delivery.unscoped.count() == 0


@pytest.mark.parametrize("status", [Appointment.Status.SOLICITADA, Appointment.Status.CANCELADA])
def test_solo_avisa_citas_confirmadas(con_correo: Agenda, status: str) -> None:
    cita(con_correo, status=status)
    assert services.recordar_citas(con_correo.org, AHORA) == 0


def test_paciente_bloqueado_por_arco_no_recibe_aviso(con_correo: Agenda) -> None:
    cita(con_correo)
    con_correo.patient.blocked_at = timezone.now()
    con_correo.patient.save(update_fields=["blocked_at"])
    assert services.recordar_citas(con_correo.org, AHORA) == 0
    assert Delivery.unscoped.count() == 0


def test_el_comando_recorre_las_organizaciones(con_correo: Agenda, monkeypatch: pytest.MonkeyPatch) -> None:
    from django.core.management import call_command
    from django.utils import timezone

    cita(con_correo)
    monkeypatch.setattr(timezone, "now", lambda: AHORA)
    call_command("monali_recordar")
    assert Delivery.unscoped.filter(evento="recordatorio_24h").count() == 1


def test_solo_consulta_entregas_de_las_citas_de_la_ventana(con_correo: Agenda) -> None:
    """El historial de avisos crece sin fin; el barrido solo pregunta por las citas de la ventana."""
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    Delivery.unscoped.create(organization=con_correo.org, evento="recordatorio_24h", referencia="vieja")
    cita(con_correo)
    with CaptureQueriesContext(connection) as consultas:
        assert services.recordar_citas(con_correo.org, AHORA) == 1
    sql = [
        q["sql"] for q in consultas if q["sql"].startswith("SELECT") and "notifications_delivery" in q["sql"]
    ]
    assert sql and all('"referencia" IN' in s for s in sql)
