"""Agregados de finanzas y agenda (fase 11c). Se comparan con un cálculo a mano."""

import json
from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import pytest
from django.test import Client

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.finance.models import Expense
from apps.finance.summary import monthly_hits
from apps.orgs.models import Membership, Organization, Role
from apps.scheduling.models import Appointment
from apps.scheduling.services import book
from tests.finance.conftest import _pago, keys
from tests.scheduling.conftest import TZ, Agenda, book_kwargs, local, open_all_week

pytestmark = pytest.mark.django_db

URL = "/api/finanzas/resumen"
NOV = {"desde": "2026-11-01", "hasta": "2026-12-01"}
S = Appointment.Status


def _get(client: Client, **params: Any) -> dict[str, Any]:
    response = client.get(URL, {**NOV, **params})
    assert response.status_code == 200, response.content
    return response.json()  # type: ignore[no-any-return]


@pytest.mark.parametrize(
    ("role", "status"),
    [
        (Role.ADMIN, 200),
        (Role.TERAPEUTA, 200),
        (Role.AUDITOR, 200),
        (Role.RECEPCIONISTA, 403),
        (Role.SUPERVISOR, 403),
    ],
)
def test_permisos_por_rol(
    role: str,
    status: int,
    clinica: Agenda,
    make_member: Callable[..., User],
    login_as: Callable[[User], Client],
) -> None:
    assert login_as(make_member(clinica.org, role)).get(URL, NOV).status_code == status


def test_el_admin_ve_todo_y_cuadra_con_el_calculo_a_mano(
    clinica: Agenda, login_as: Callable[[User], Client]
) -> None:
    out = _get(login_as(clinica.admin))
    # 500 + 600 + 700; ni el anulado ni el anticipo de octubre.
    assert out["ingresos"] == {"cobrados": "1800.00", "pendientes": "300.00"}  # 800 - 500 de la primera
    assert out["gastos"] == "6950.00"  # 6500 de renta + 450 de material
    assert out["utilidad"] == "-5150.00"
    assert out["citas"]["por_estado"] == {
        "solicitada": 0,
        "confirmada": 1,
        "cancelada": 1,
        "no_asistio": 1,
        "completada": 3,
    }
    assert out["citas"]["tasa_no_asistio"] == 0.25  # 1 de 4 que debieron ocurrir
    # Nuevos: Ana, Beto y Caro. Activos: los mismos. Inactiva: Dani (vino en octubre, no en noviembre).
    assert out["pacientes"] == {"nuevos": 3, "activos": 3, "inactivos": 1}
    salas = {o["sala"]: o["horas"] for o in out["ocupacion"]}
    assert salas == {clinica.rooms[0].pk: 2.5, clinica.rooms[1].pk: 0.83}  # 3 y 1 citas de 50 min
    t0, t1 = clinica.therapists
    por = {p["terapeuta"]: p for p in out["por_terapeuta"]}
    assert por[t0.pk] == {
        "terapeuta": t0.pk,
        "cobrados": "1100.00",
        "pendientes": "300.00",
        "citas_completadas": 2,
    }
    assert por[t1.pk] == {
        "terapeuta": t1.pk,
        "cobrados": "700.00",
        "pendientes": "0.00",
        "citas_completadas": 1,
    }
    assert AuditEvent.objects.filter(action="finanzas.resumen").count() == 1


def test_el_desglose_cuadra_aunque_cambie_el_rol(
    clinica: Agenda, make_member: Callable[..., User], login_as: Callable[[User], Client]
) -> None:
    t1 = clinica.therapists[1]
    t2 = make_member(clinica.org, Role.TERAPEUTA)
    open_all_week(clinica.org, t2)
    diciembre = book(
        clinica.org, **book_kwargs(clinica, therapist=t2, start=datetime(2026, 12, 7, 10, tzinfo=TZ))
    )
    _pago(diciembre, "250", local(2, 9))  # anticipo cobrado en noviembre de una cita de diciembre
    Membership.unscoped.filter(user__in=[t1, t2]).update(role=Role.RECEPCIONISTA)
    out = _get(login_as(clinica.admin))
    por = {p["terapeuta"]: p for p in out["por_terapeuta"]}
    assert por[t1.pk]["cobrados"] == "700.00" and por[t2.pk]["cobrados"] == "250.00"
    assert out["ingresos"] == {"cobrados": "2050.00", "pendientes": "300.00"}
    for campo in ("cobrados", "pendientes"):
        assert sum(Decimal(p[campo]) for p in out["por_terapeuta"]) == Decimal(out["ingresos"][campo])


def test_el_terapeuta_solo_ve_lo_suyo(clinica: Agenda, login_as: Callable[[User], Client]) -> None:
    t0, t1 = clinica.therapists
    client = login_as(t0)
    out = _get(client, terapeuta=t1.pk)  # pedir lo de otro no cambia nada
    assert out == _get(client)
    assert out["ingresos"] == {"cobrados": "1100.00", "pendientes": "300.00"}
    assert out["gastos"] == "450.00"  # la renta no es suya
    assert "por_terapeuta" not in out


def test_sin_comparacion_por_terapeuta_para_auditor_ni_en_monousuario(
    clinica: Agenda, make_member: Callable[..., User], login_as: Callable[[User], Client]
) -> None:
    assert "por_terapeuta" not in _get(login_as(make_member(clinica.org, Role.AUDITOR)))
    clinica.org.mode = Organization.Mode.MONO
    clinica.org.save()
    assert "por_terapeuta" not in _get(login_as(clinica.admin))


def test_filtros(clinica: Agenda, login_as: Callable[[User], Client]) -> None:
    client = login_as(clinica.admin)
    linea = _get(client, modalidad="en_linea")
    assert linea["ingresos"]["cobrados"] == "700.00"
    assert linea["gastos"] is None and linea["utilidad"] is None  # un gasto no tiene modalidad
    assert _get(client, tipo=clinica.online.pk)["ingresos"]["cobrados"] == "700.00"
    centro = _get(client, consultorio=clinica.rooms[0].location_id)
    assert centro["ingresos"]["cobrados"] == "1100.00"  # la cita en línea no tiene sala
    assert centro["gastos"] == "450.00"
    assert _get(client, terapeuta=clinica.therapists[1].pk)["ingresos"]["cobrados"] == "700.00"


def test_rango_invalido(clinica: Agenda, login_as: Callable[[User], Client]) -> None:
    response = login_as(clinica.admin).get(URL, {"desde": "2026-12-01", "hasta": "2026-11-01"})
    assert response.status_code == 400


ALLOWED = {
    "moneda", "ingresos", "cobrados", "pendientes", "gastos", "utilidad", "citas", "por_estado",
    "tasa_no_asistio", *S.values, "pacientes", "nuevos", "activos", "inactivos", "ocupacion", "sala",
    "horas", "por_terapeuta", "terapeuta", "citas_completadas",
}  # fmt: skip


def test_ninguna_respuesta_trae_la_capa_b(clinica: Agenda, login_as: Callable[[User], Client]) -> None:
    for user in (clinica.admin, clinica.therapists[0]):
        out = _get(login_as(user))
        assert keys(out) <= ALLOWED
        text = json.dumps(out)
        assert "Ana" not in text and "Prueba López" not in text and "sintético" not in text


@pytest.mark.parametrize(
    ("fecha", "hasta", "rango", "veces"),
    [
        (date(2026, 1, 31), None, (date(2026, 2, 1), date(2026, 4, 1)), 2),  # 28 de feb y 31 de mar
        (date(2026, 1, 31), date(2026, 3, 15), (date(2026, 2, 1), date(2026, 5, 1)), 1),
        (date(2026, 3, 10), None, (date(2026, 2, 1), date(2026, 5, 1)), 2),  # empieza dentro del rango
        (date(2026, 3, 10), date(2026, 3, 10), (date(2026, 3, 10), date(2026, 3, 11)), 1),  # hasta incluido
        (date(2025, 12, 1), None, (date(2026, 1, 2), date(2026, 2, 1)), 0),
    ],
)
def test_recurrencia_mensual(fecha: date, hasta: date | None, rango: tuple[date, date], veces: int) -> None:
    assert monthly_hits(Expense(date=fecha, until=hasta, monthly=True), *rango) == veces
