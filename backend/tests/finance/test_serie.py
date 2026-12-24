"""Serie mensual para las gráficas del panel (fase 11f). Cuadra con el cálculo a mano."""

import json
from collections.abc import Callable
from typing import Any

import pytest
from django.test import Client

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.orgs.models import Role
from tests.finance.conftest import keys
from tests.scheduling.conftest import Agenda

pytestmark = pytest.mark.django_db

URL = "/api/finanzas/serie"
DOS: dict[str, Any] = {"hasta": "2026-11", "meses": 2}


def _get(client: Client, **params: Any) -> dict[str, Any]:
    response = client.get(URL, {**DOS, **params})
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
    assert login_as(make_member(clinica.org, role)).get(URL, DOS).status_code == status


def test_el_admin_cuadra_mes_a_mes(clinica: Agenda, login_as: Callable[[User], Client]) -> None:
    out = _get(login_as(clinica.admin))
    assert out["moneda"] == "MXN"
    assert out["meses"] == [
        # Octubre: el anticipo de 200; renta 6500 + 300; la cita completada de Dani.
        {
            "mes": "2026-10",
            "cobrados": "200.00",
            "gastos": "6800.00",
            "utilidad": "-6600.00",
            "completadas": 1,
            "no_asistio": 0,
        },
        # Noviembre: lo mismo que el resumen (test_resumen.py).
        {
            "mes": "2026-11",
            "cobrados": "1800.00",
            "gastos": "6950.00",
            "utilidad": "-5150.00",
            "completadas": 3,
            "no_asistio": 1,
        },
    ]
    assert AuditEvent.objects.filter(action="finanzas.serie").count() == 1  # uno por petición, no por mes


def test_el_terapeuta_solo_ve_lo_suyo(clinica: Agenda, login_as: Callable[[User], Client]) -> None:
    oct_, nov = _get(login_as(clinica.therapists[0]))["meses"]
    assert (oct_["cobrados"], oct_["gastos"], oct_["completadas"]) == ("200.00", "0.00", 1)
    assert (nov["cobrados"], nov["gastos"], nov["completadas"]) == ("1100.00", "450.00", 2)
    otro = _get(login_as(clinica.therapists[1]))["meses"][1]
    assert (otro["cobrados"], otro["gastos"], otro["completadas"]) == ("700.00", "0.00", 1)


def test_los_meses_cruzan_el_año(clinica: Agenda, login_as: Callable[[User], Client]) -> None:
    out = _get(login_as(clinica.admin), hasta="2027-01", meses=4)
    assert [m["mes"] for m in out["meses"]] == ["2026-10", "2026-11", "2026-12", "2027-01"]


@pytest.mark.parametrize(
    "params",
    [{"meses": 0}, {"meses": 25}, {"hasta": "2026-13"}, {"hasta": "noviembre"}],
)
def test_parametros_invalidos(
    params: dict[str, Any], clinica: Agenda, login_as: Callable[[User], Client]
) -> None:
    assert login_as(clinica.admin).get(URL, {**DOS, **params}).status_code in (400, 422)


def test_ninguna_respuesta_trae_la_capa_b(clinica: Agenda, login_as: Callable[[User], Client]) -> None:
    allowed = {"moneda", "meses", "mes", "cobrados", "gastos", "utilidad", "completadas", "no_asistio"}
    for user in (clinica.admin, clinica.therapists[0]):
        out = _get(login_as(user))
        assert keys(out) <= allowed
        text = json.dumps(out)
        assert "Ana" not in text and "Prueba López" not in text and "sintético" not in text
