"""Anticipos y pagos ligados a una cita, y su recibo (fase 10f). No es comprobante fiscal."""

from collections.abc import Callable
from typing import Any

import pytest
from django.test import Client

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.orgs.models import Role
from apps.scheduling.models import Appointment, Payment
from apps.scheduling.services import book
from tests.conftest import post
from tests.scheduling.conftest import Agenda, book_kwargs

pytestmark = pytest.mark.django_db


@pytest.fixture
def as_user(login_as: Callable[[User], Client]) -> Callable[[User], Client]:
    return login_as


@pytest.fixture
def cita(agenda: Agenda) -> Appointment:
    return book(agenda.org, **book_kwargs(agenda, status=Appointment.Status.CONFIRMADA))


def _pagar(client: Client, cita: Appointment, monto: str, tipo: str = "anticipo") -> Any:
    body = {"monto": monto, "tipo": tipo, "metodo": "transferencia"}
    return post(client, f"/api/agenda/citas/{cita.uid}/pagos", body)


def test_anticipo_registra_y_calcula_saldo(
    agenda: Agenda, cita: Appointment, as_user: Callable[[User], Client]
) -> None:
    admin = as_user(agenda.admin)
    res = _pagar(admin, cita, "300")
    assert res.status_code == 200
    assert res.json()["numero"] == 1

    resumen = admin.get(f"/api/agenda/citas/{cita.uid}/pagos").json()
    assert (resumen["precio"], resumen["pagado"], resumen["saldo"], resumen["moneda"]) == (
        "800.00",
        "300.00",
        "500.00",
        "MXN",
    )
    assert AuditEvent.objects.filter(action="pago.alta").count() == 1
    assert AuditEvent.objects.filter(action="pago.listar").count() == 1  # la lectura también queda


@pytest.mark.parametrize("monto", ["0", "-5"])
def test_monto_debe_ser_positivo(
    monto: str, agenda: Agenda, cita: Appointment, as_user: Callable[[User], Client]
) -> None:
    assert _pagar(as_user(agenda.admin), cita, monto).status_code == 422
    assert Payment.unscoped.count() == 0


def test_numeros_de_recibo_son_consecutivos(
    agenda: Agenda, cita: Appointment, as_user: Callable[[User], Client]
) -> None:
    admin = as_user(agenda.admin)
    assert _pagar(admin, cita, "100").json()["numero"] == 1
    assert _pagar(admin, cita, "200", tipo="pago").json()["numero"] == 2


def test_anular_conserva_el_pago_y_devuelve_el_saldo(
    agenda: Agenda, cita: Appointment, as_user: Callable[[User], Client]
) -> None:
    admin = as_user(agenda.admin)
    pago = _pagar(admin, cita, "300").json()

    assert as_user(agenda.admin).post(f"/api/agenda/pagos/{pago['uid']}/anular").status_code == 200
    resumen = admin.get(f"/api/agenda/citas/{cita.uid}/pagos").json()
    assert resumen["saldo"] == "800.00"
    assert [(p["numero"], p["anulado"]) for p in resumen["pagos"]] == [(1, True)]
    assert Payment.unscoped.filter(number=1, voided_at__isnull=True).count() == 0  # sigue en la base
    assert admin.post(f"/api/agenda/pagos/{pago['uid']}/anular").status_code == 409


def test_recepcionista_registra_pero_no_anula(
    agenda: Agenda, cita: Appointment, make_member: Callable[..., User], as_user: Callable[[User], Client]
) -> None:
    reception = as_user(make_member(agenda.org, Role.RECEPCIONISTA))
    pago = _pagar(reception, cita, "100").json()
    assert reception.post(f"/api/agenda/pagos/{pago['uid']}/anular").status_code == 403


@pytest.mark.parametrize("role", [Role.SUPERVISOR, Role.AUDITOR])
def test_otros_roles_no_ven_pagos(
    role: str,
    agenda: Agenda,
    cita: Appointment,
    make_member: Callable[..., User],
    as_user: Callable[[User], Client],
) -> None:
    client = as_user(make_member(agenda.org, role))
    assert client.get(f"/api/agenda/citas/{cita.uid}/pagos").status_code == 403
    assert _pagar(client, cita, "100").status_code == 403


def test_no_se_cobra_una_cita_cancelada(agenda: Agenda, as_user: Callable[[User], Client]) -> None:
    cancelada = book(agenda.org, **book_kwargs(agenda, status=Appointment.Status.CANCELADA))
    res = _pagar(as_user(agenda.admin), cancelada, "100")
    assert (res.status_code, res.json()["code"]) == (409, "cancelada")


def test_terapeuta_solo_cobra_sus_citas(agenda: Agenda, as_user: Callable[[User], Client]) -> None:
    ajena = book(agenda.org, **book_kwargs(agenda, therapist=agenda.therapists[1], room=agenda.rooms[1]))
    assert _pagar(as_user(agenda.therapists[0]), ajena, "100").status_code == 404


def test_el_monto_no_se_edita(agenda: Agenda, cita: Appointment, as_user: Callable[[User], Client]) -> None:
    pago = _pagar(as_user(agenda.admin), cita, "300").json()
    # No hay ruta para editar: el monto solo cambia anulando y registrando otro.
    patch = as_user(agenda.admin).patch(
        f"/api/agenda/pagos/{pago['uid']}", {"monto": "1"}, content_type="application/json"
    )
    assert patch.status_code in {404, 405}


def test_recibo_trae_datos_administrativos_y_registra_la_exportacion(
    agenda: Agenda, cita: Appointment, as_user: Callable[[User], Client]
) -> None:
    admin = as_user(agenda.admin)
    pago = _pagar(admin, cita, "300").json()
    recibo = admin.post(f"/api/agenda/pagos/{pago['uid']}/recibo").json()
    assert (recibo["numero"], recibo["monto"], recibo["moneda"], recibo["anulado"]) == (
        1,
        "300.00",
        "MXN",
        False,
    )
    assert recibo["paciente"] == "Ana Prueba López"
    assert recibo["concepto"] == "Sesión"
    assert "notas" not in str(recibo)
    assert AuditEvent.objects.filter(action="pago.recibo").count() == 1
