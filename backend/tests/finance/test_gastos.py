"""Gastos del consultorio (fase 11b). Capa A: ni el concepto ni el monto son texto clínico."""

from collections.abc import Callable
from typing import Any

import pytest
from django.test import Client

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.finance.models import Expense
from apps.orgs.models import Location, Organization, Role, Room
from tests.conftest import post

pytestmark = pytest.mark.django_db

URL = "/api/finanzas/gastos"
RANGO = {"desde": "2026-11-01", "hasta": "2026-12-01"}


def _gasto(**kw: Any) -> dict[str, Any]:
    return {
        "concepto": "Renta de noviembre",
        "categoria": "renta",
        "monto": "6500",
        "fecha": "2026-11-05",
        **kw,
    }


@pytest.fixture
def org(make_org: Callable[..., Organization]) -> Organization:
    return make_org(mode=Organization.Mode.MULTI)


@pytest.mark.parametrize(
    ("role", "lee", "escribe"),
    [
        (Role.ADMIN, 200, 200),
        (Role.TERAPEUTA, 200, 200),
        (Role.AUDITOR, 200, 403),
        (Role.RECEPCIONISTA, 403, 403),
        (Role.SUPERVISOR, 403, 403),
    ],
)
def test_permisos_por_rol(
    role: str,
    lee: int,
    escribe: int,
    org: Organization,
    make_member: Callable[..., User],
    login_as: Callable[[User], Client],
) -> None:
    client = login_as(make_member(org, role))
    assert client.get(URL, RANGO).status_code == lee
    assert post(client, URL, _gasto()).status_code == escribe


def test_alta_lista_edita_y_borra_con_bitacora(
    org: Organization, make_member: Callable[..., User], login_as: Callable[[User], Client]
) -> None:
    admin = login_as(make_member(org, Role.ADMIN))
    uid = post(admin, URL, _gasto()).json()["uid"]

    lista = admin.get(URL, RANGO).json()
    assert lista["moneda"] == "MXN"
    assert [(g["concepto"], g["monto"]) for g in lista["gastos"]] == [("Renta de noviembre", "6500.00")]

    assert post(admin, f"{URL}/{uid}", {"monto": "7000"}, method="patch").json()["monto"] == "7000.00"
    assert admin.delete(f"{URL}/{uid}").status_code == 204
    assert not Expense.unscoped.exists()

    acciones = list(AuditEvent.objects.filter(action__startswith="gasto.").values_list("action", "data"))
    assert [a for a, _d in acciones] == ["gasto.alta", "gasto.listar", "gasto.editar", "gasto.borrar"]
    assert all("Renta" not in str(d) for _a, d in acciones)  # el concepto no va a la bitácora


def test_periodo_incluye_los_mensuales_vigentes(
    org: Organization, make_member: Callable[..., User], login_as: Callable[[User], Client]
) -> None:
    admin = login_as(make_member(org, Role.ADMIN))
    post(admin, URL, _gasto(concepto="Internet", fecha="2026-01-10", mensual=True))
    post(admin, URL, _gasto(concepto="Luz vieja", fecha="2026-01-10", mensual=True, hasta="2026-06-30"))
    post(admin, URL, _gasto(concepto="Octubre", fecha="2026-10-10"))

    conceptos = [g["concepto"] for g in admin.get(URL, RANGO).json()["gastos"]]
    assert conceptos == ["Internet"]


def test_terapeuta_solo_ve_y_edita_lo_suyo(
    org: Organization, make_member: Callable[..., User], login_as: Callable[[User], Client]
) -> None:
    admin_user = make_member(org, Role.ADMIN)
    ana, beto = make_member(org, Role.TERAPEUTA), make_member(org, Role.TERAPEUTA)
    admin, cliente_ana = login_as(admin_user), login_as(ana)

    de_beto = post(admin, URL, _gasto(terapeuta=beto.pk)).json()["uid"]
    propio = post(cliente_ana, URL, _gasto(terapeuta=beto.pk)).json()  # se fuerza a su nombre
    assert propio["terapeuta"] == ana.pk

    assert [g["uid"] for g in cliente_ana.get(URL, RANGO).json()["gastos"]] == [propio["uid"]]
    assert post(cliente_ana, f"{URL}/{de_beto}", {"monto": "1"}, method="patch").status_code == 404
    assert cliente_ana.delete(f"{URL}/{de_beto}").status_code == 404
    assert (
        post(cliente_ana, f"{URL}/{propio['uid']}", {"terapeuta": beto.pk}, method="patch").json()[
            "terapeuta"
        ]
        == ana.pk
    )
    assert len(admin.get(URL, RANGO).json()["gastos"]) == 2


@pytest.mark.parametrize(
    "cambio",
    [{"monto": "0"}, {"monto": "-5"}, {"concepto": ""}, {"mensual": True, "hasta": "2026-11-01"}],
)
def test_datos_invalidos(
    cambio: dict[str, Any],
    org: Organization,
    make_member: Callable[..., User],
    login_as: Callable[[User], Client],
) -> None:
    res = post(login_as(make_member(org, Role.ADMIN)), URL, _gasto(**cambio))
    assert res.status_code in (400, 422)
    assert not Expense.unscoped.exists()


def test_sala_o_terapeuta_de_otra_organizacion(
    org: Organization,
    make_org: Callable[..., Organization],
    make_member: Callable[..., User],
    login_as: Callable[[User], Client],
) -> None:
    otra = make_org()
    sala_ajena = Room.unscoped.create(
        organization=otra, location=Location.unscoped.create(organization=otra, name="X"), name="Sala"
    )
    admin = login_as(make_member(org, Role.ADMIN))
    assert post(admin, URL, _gasto(sala=sala_ajena.pk)).status_code == 400
    assert post(admin, URL, _gasto(terapeuta=make_member(otra, Role.TERAPEUTA).pk)).status_code == 400
    assert not Expense.unscoped.exists()


def test_sala_se_asigna_y_se_quita(
    org: Organization, make_member: Callable[..., User], login_as: Callable[[User], Client]
) -> None:
    sala = Room.unscoped.create(
        organization=org, location=Location.unscoped.create(organization=org, name="Centro"), name="Sala 1"
    )
    admin = login_as(make_member(org, Role.ADMIN))
    gasto = post(admin, URL, _gasto(sala=sala.pk)).json()
    assert gasto["sala"] == sala.pk
    assert post(admin, f"{URL}/{gasto['uid']}", {"sala": None}, method="patch").json()["sala"] is None
