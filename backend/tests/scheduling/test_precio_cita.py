"""El precio de una cita se congela al completarla (fase 11a): cambiar el precio del tipo después
no mueve los ingresos de citas ya atendidas."""

from decimal import Decimal

import pytest
from django.http import HttpRequest

from apps.assessments.api import _complete
from apps.scheduling.models import Appointment
from apps.scheduling.services import book, change
from tests.scheduling.conftest import Agenda, book_kwargs, local

pytestmark = pytest.mark.django_db


def test_completar_congela_el_precio_del_tipo(agenda: Agenda) -> None:
    cita = book(agenda.org, **book_kwargs(agenda, status=Appointment.Status.CONFIRMADA))
    _complete(HttpRequest(), agenda.org.id, cita.uid)

    agenda.type.price = Decimal("950")
    agenda.type.save()
    cita.refresh_from_db()

    assert (cita.status, cita.price) == (Appointment.Status.COMPLETADA, Decimal("800"))


def test_completar_desde_la_agenda_o_al_agendar_congela_el_precio(agenda: Agenda) -> None:
    cita = book(agenda.org, **book_kwargs(agenda, status=Appointment.Status.CONFIRMADA))
    change(cita, status=Appointment.Status.COMPLETADA)
    pasada = book(agenda.org, **book_kwargs(agenda, start=local(1, 10), status=Appointment.Status.COMPLETADA))

    agenda.type.price = Decimal("950")
    agenda.type.save()
    cita.refresh_from_db()
    pasada.refresh_from_db()

    assert (cita.price, pasada.price) == (Decimal("800"), Decimal("800"))
