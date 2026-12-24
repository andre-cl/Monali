"""Importar pacientes desde un CSV (fase 12d): vista previa, validación y todo o nada."""

import random
from collections.abc import Callable

import pytest
from django.test import Client

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.country_mx.synthetic import synthetic_curp
from apps.orgs.models import Organization, Role
from apps.patients.models import Patient
from apps.patients.services import get_data
from apps.transfers import csv_pacientes
from tests.conftest import database_contains, fake, post

pytestmark = pytest.mark.django_db

URL = "/api/importaciones/pacientes-csv"
rng = random.Random(12)


@pytest.fixture
def org(make_org: Callable[..., Organization]) -> Organization:
    return make_org()


@pytest.fixture
def admin(org: Organization, make_member: Callable[..., User], login_as: Callable[[User], Client]) -> Client:
    return login_as(make_member(org, Role.ADMIN))


def _csv(rows: list[list[str]], sep: str = ",") -> str:
    head = ["Nombres", "Apellidos", "Fecha de nacimiento", "Teléfono", "CURP"]
    return "\n".join(sep.join(r) for r in [head, *rows]) + "\n"


def _row(**kw: str) -> list[str]:
    return [
        kw.get("nombres", fake.first_name()),
        kw.get("apellidos", fake.last_name()),
        kw.get("fecha", "07/03/1990"),
        kw.get("telefono", "5512345678"),
        kw.get("curp", synthetic_curp(rng)),
    ]


MAPEO = {
    "Nombres": "nombres",
    "Apellidos": "apellidos",
    "Fecha de nacimiento": "fecha_nacimiento",
    "Teléfono": "telefono",
    "CURP": "pais.curp",
}


@pytest.mark.parametrize("sep", [",", ";"])
def test_vista_previa_adivina_el_mapeo_y_no_crea_nada(admin: Client, sep: str) -> None:
    texto = _csv([_row(nombres="José", fecha="07/03/1990"), _row()], sep)
    r = post(admin, URL, {"texto": texto, "mapeo": None, "confirmar": False})
    assert r.status_code == 200, r.json()
    body = r.json()
    assert body["columnas"] == list(MAPEO)
    assert "pais.curp" in body["campos"]
    assert body["mapeo"] == MAPEO
    assert body["total"] == 2
    assert body["errores"] == [] and body["duplicados"] == []
    assert body["filas"][0]["nombres"] == "José"
    assert body["filas"][0]["fecha_nacimiento"] == "1990-03-07"
    assert Patient.unscoped.count() == 0


def test_confirmar_crea_cifrado_y_queda_en_la_bitacora(admin: Client) -> None:
    curp = synthetic_curp(rng)
    texto = _csv([_row(apellidos="CANARIO-CSV", curp=curp.lower()), _row()])
    r = post(admin, URL, {"texto": texto, "mapeo": MAPEO, "confirmar": True})
    assert r.status_code == 200, r.json()
    assert r.json() == {"creados": 2, "omitidos": 0}
    data = [get_data(p) for p in Patient.unscoped.order_by("id")]
    assert data[0]["apellidos"] == "CANARIO-CSV"
    assert data[0]["pais"] == {"curp": curp}
    assert data[0]["fecha_nacimiento"] == "1990-03-07"
    assert database_contains("CANARIO-CSV") == []
    altas = AuditEvent.objects.filter(action="pacientes.alta")
    assert altas.count() == 2 and all(e.data == {"origen": "csv"} for e in altas)
    resumen = AuditEvent.objects.get(action="importacion.csv")
    assert resumen.data == {"filas": 2, "creados": 2, "omitidos": 0}


def test_una_fila_invalida_no_crea_nada(admin: Client) -> None:
    texto = _csv([_row(), _row(curp="MALA"), _row(nombres=" ")])
    previa = post(admin, URL, {"texto": texto, "mapeo": MAPEO, "confirmar": False}).json()
    assert [e["fila"] for e in previa["errores"]] == [3, 4]  # la fila 1 es el encabezado
    r = post(admin, URL, {"texto": texto, "mapeo": MAPEO, "confirmar": True})
    assert r.status_code == 422
    assert r.json()["code"] == "filas" and len(r.json()["errores"]) == 2
    assert Patient.unscoped.count() == 0


def test_fecha_ilegible_es_error(admin: Client) -> None:
    previa = post(admin, URL, {"texto": _csv([_row(fecha="31/31/1990")]), "mapeo": MAPEO, "confirmar": False})
    assert previa.json()["errores"][0]["fila"] == 2


def test_los_duplicados_se_omiten(admin: Client) -> None:
    curp = synthetic_curp(rng)
    texto = _csv([_row(curp=curp)])
    post(admin, URL, {"texto": texto, "mapeo": MAPEO, "confirmar": True})
    # Otra vez la misma lista, más una fila repetida dentro del archivo.
    otra = _row(nombres="Luz", apellidos="Mar", fecha="01/01/1980", curp="")
    texto = _csv([_row(curp=curp), otra, otra, _row()])
    previa = post(admin, URL, {"texto": texto, "mapeo": MAPEO, "confirmar": False}).json()
    assert previa["duplicados"] == [2, 4]
    assert post(admin, URL, {"texto": texto, "mapeo": MAPEO, "confirmar": True}).json() == {
        "creados": 2,
        "omitidos": 2,
    }
    assert Patient.unscoped.count() == 3


def test_mapeo_sin_nombres_o_con_campo_desconocido(admin: Client) -> None:
    texto = _csv([_row()])
    r = post(admin, URL, {"texto": texto, "mapeo": {"Nombres": "nombres"}, "confirmar": False})
    assert r.status_code == 400 and r.json()["code"] == "mapeo"
    r = post(admin, URL, {"texto": texto, "mapeo": {**MAPEO, "CURP": "pais.rfc"}, "confirmar": False})
    assert r.status_code == 400 and r.json()["code"] == "mapeo"


def test_tope_de_filas(admin: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(csv_pacientes, "MAX_FILAS", 2)
    r = post(admin, URL, {"texto": _csv([_row(), _row(), _row()]), "mapeo": MAPEO, "confirmar": False})
    assert r.status_code == 400 and r.json()["code"] == "tamano"


@pytest.mark.parametrize("role", [Role.TERAPEUTA, Role.RECEPCIONISTA])
def test_solo_admin(
    org: Organization, make_member: Callable[..., User], login_as: Callable[[User], Client], role: str
) -> None:
    client = login_as(make_member(org, role))
    assert post(client, URL, {"texto": _csv([_row()]), "mapeo": None, "confirmar": False}).status_code == 403
