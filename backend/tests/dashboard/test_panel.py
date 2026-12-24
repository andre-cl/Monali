"""Inicio: catálogo en código, acomodo en cuadrícula por membresía, sin datos."""

import importlib
from collections.abc import Callable
from typing import Any

import pytest
from django.test import Client

from apps.accounts.models import User
from apps.dashboard.api import CATALOGO, COLUMNAS, FILAS, PRESETS
from apps.orgs.models import Membership, Organization, Role
from apps.orgs.permissions import can
from tests.conftest import post

pytestmark = pytest.mark.django_db

URL = "/api/panel"
ROLES = list(Role)


def caja(id_: str, x: int = 0, y: int = 0, w: int = 2, h: int = 2) -> dict[str, Any]:
    return {"id": id_, "x": x, "y": y, "w": w, "h": h}


def ids(colocados: list[dict[str, Any]]) -> list[str]:
    return [c["id"] for c in colocados]


@pytest.fixture
def member(
    make_org: Callable[..., Organization],
    make_member: Callable[..., User],
    login_as: Callable[[User], Client],
) -> Callable[[str], Client]:
    org = make_org(mode=Organization.Mode.MULTI)
    return lambda role: login_as(make_member(org, role))


@pytest.mark.parametrize("widget", sorted(CATALOGO))
@pytest.mark.parametrize("role", ROLES)
def test_rol_por_widget(role: Role, widget: str, member: Callable[[str], Client]) -> None:
    """Puerta de salida: un subpanel fuera del permiso del rol no se ofrece ni se puede guardar."""
    client = member(role)
    response = client.get(URL)
    if not can(role, "panel.usar"):
        assert response.status_code == 403
        return
    permitido = can(role, CATALOGO[widget][0])
    assert (widget in ids(response.json()["ofrecidos"])) is permitido
    assert post(client, URL, {"widgets": [caja(widget)]}, "put").status_code == (200 if permitido else 400)


@pytest.mark.parametrize("role", [Role.ADMIN, Role.TERAPEUTA, Role.RECEPCIONISTA, Role.AUDITOR])
def test_preset_por_rol_y_restablecer(role: Role, member: Callable[[str], Client]) -> None:
    client = member(role)
    assert client.get(URL).json()["widgets"] == PRESETS[role]
    propio = [caja("semana" if role == Role.RECEPCIONISTA else "cobrado", 0, 0, 4, 3)]
    assert post(client, URL, {"widgets": propio}, "put").json()["widgets"] == propio
    assert client.get(URL).json()["widgets"] == propio
    assert client.delete(URL).status_code == 200
    assert client.get(URL).json()["widgets"] == PRESETS[role]


def test_presets_caben_sin_encimarse() -> None:
    for preset in PRESETS.values():
        celdas = [(c["x"] + i, c["y"] + j) for c in preset for i in range(c["w"]) for j in range(c["h"])]
        assert len(celdas) == len(set(celdas))
        assert all(c["x"] + c["w"] <= COLUMNAS for c in preset)
        # Inicio cabe en una pantalla de escritorio, sin scroll.
        assert all(c["y"] + c["h"] <= FILAS for c in preset)


def test_la_recepcionista_ve_sus_citas_y_nada_de_dinero(member: Callable[[str], Client]) -> None:
    body = member(Role.RECEPCIONISTA).get(URL).json()
    assert set(ids(body["ofrecidos"])) == {"citas_hoy", "ya_pasaron", "semana"}


def test_rechaza_ids_ajenos_repetidos_y_encimados(member: Callable[[str], Client]) -> None:
    client = member(Role.ADMIN)
    assert post(client, URL, {"widgets": [caja("nombre_paciente")]}, "put").status_code == 400
    assert post(client, URL, {"widgets": [caja("cobrado"), caja("cobrado", 4)]}, "put").status_code == 400
    # Encimados: gastos toca la esquina de cobrado.
    assert post(client, URL, {"widgets": [caja("cobrado"), caja("gastos", 1, 1)]}, "put").status_code == 400
    # Se sale por la derecha.
    assert post(client, URL, {"widgets": [caja("cobrado", 11)]}, "put").status_code == 400
    # Se sale por abajo: Inicio mide una pantalla.
    assert post(client, URL, {"widgets": [caja("cobrado", 0, FILAS - 1)]}, "put").status_code == 400
    assert post(client, URL, {"widgets": [caja("cobrado", 0, FILAS - 2)]}, "put").status_code == 200


@pytest.mark.parametrize(
    "fuera",
    [{"x": -1}, {"y": -1}, {"y": 200}, {"w": 1}, {"h": 1}, {"w": 13}, {"h": 13}],
)
def test_rechaza_medidas_fuera_de_rango(fuera: dict[str, int], member: Callable[[str], Client]) -> None:
    """Frontera de confianza: el esquema no deja pasar tamaños ni posiciones absurdas."""
    response = post(member(Role.ADMIN), URL, {"widgets": [caja("cobrado") | fuera]}, "put")
    assert response.status_code in (400, 422)


def test_lo_guardado_fuera_del_permiso_no_se_devuelve(
    make_org: Callable[..., Organization],
    make_member: Callable[..., User],
    login_as: Callable[[User], Client],
) -> None:
    """Si al rol le quitan un permiso (o cambia de rol), sus subpaneles viejos desaparecen al leer."""
    user = make_member(make_org(), Role.AUDITOR)
    Membership.unscoped.filter(user=user).update(panel=[caja("cobrado"), caja("citas_hoy", 4)])
    assert login_as(user).get(URL).json()["widgets"] == [caja("cobrado")]


def test_lo_guardado_bajo_la_pantalla_no_se_devuelve(
    make_org: Callable[..., Organization],
    make_member: Callable[..., User],
    login_as: Callable[[User], Client],
) -> None:
    """Acomodos de antes del tope de filas: lo de bajo la pantalla se quita al leer."""
    user = make_member(make_org(), Role.ADMIN)
    Membership.unscoped.filter(user=user).update(panel=[caja("cobrado"), caja("gastos", 0, FILAS - 1)])
    body = login_as(user).get(URL).json()
    assert body["widgets"] == [caja("cobrado")]
    assert "gastos" in ids(body["ofrecidos"])


def test_solo_ids_del_catalogo(member: Callable[[str], Client]) -> None:
    """Puerta de salida: el panel no devuelve campos de la capa B, solo ids del catálogo y medidas."""
    body = member(Role.TERAPEUTA).get(URL).json()
    assert set(body) == {"ofrecidos", "widgets"}
    assert set(ids(body["ofrecidos"])) | set(ids(body["widgets"])) <= set(CATALOGO)
    assert all(set(o) == {"id", "w", "h"} for o in body["ofrecidos"])
    assert all(set(c) <= {"id", "x", "y", "w", "h", "periodo", "atras", "alcance"} for c in body["widgets"])


def test_por_terapeuta_solo_en_multiusuario(
    make_org: Callable[..., Organization],
    make_member: Callable[..., User],
    login_as: Callable[[User], Client],
) -> None:
    """Con un solo usuario no hay a quién comparar: el subpanel no se ofrece ni se guarda."""
    client = login_as(make_member(make_org(mode=Organization.Mode.MONO), Role.ADMIN))
    body = client.get(URL).json()
    assert "por_terapeuta" not in ids(body["ofrecidos"]) and "por_terapeuta" not in ids(body["widgets"])
    assert post(client, URL, {"widgets": [caja("por_terapeuta", 0, 0, 12, 4)]}, "put").status_code == 400


def test_la_migracion_conserva_la_lista_vieja() -> None:
    """0017: una lista de ids pasa a acomodo; Mi día arriba (si el rol lo tenía) y lo elegido debajo."""
    migracion = importlib.import_module("apps.orgs.migrations.0017_panel_acomodo")
    terapeuta = migracion.acomodar(["gastos", "serie_mensual"], Role.TERAPEUTA)
    assert ids(terapeuta) == ["citas_hoy", "expedientes", "ya_pasaron", "semana", "gastos", "serie_mensual"]
    assert terapeuta[4] == caja("gastos", 0, 8, 3, 2) and terapeuta[5] == caja("serie_mensual", 0, 10, 12, 4)
    auditor = migracion.acomodar(["cobrado"], Role.AUDITOR)
    assert auditor == [caja("cobrado", 0, 0, 3, 2)]
    assert migracion.desacomodar(terapeuta) == ids(terapeuta)


def test_pacientes_atendidos_es_un_numero_de_finanzas() -> None:
    """Estadísticas muestra los pacientes atendidos; lo ve quien ve finanzas."""
    assert CATALOGO["pacientes_total"] == ("finanzas.ver", 3, 2)


def test_guarda_el_periodo_de_cada_widget(member: Callable[[str], Client]) -> None:
    """Cada caja guarda su periodo relativo; el de omisión (este mes) no se escribe."""
    client = member(Role.ADMIN)
    puestos = [
        caja("cobrado") | {"periodo": "semana", "atras": 1},
        caja("gastos", 2) | {"periodo": "mes", "atras": 0},
    ]
    assert post(client, URL, {"widgets": puestos}, "put").status_code == 200
    assert client.get(URL).json()["widgets"] == [puestos[0], caja("gastos", 2)]


@pytest.mark.parametrize(
    "periodo",
    [{"atras": -1}, {"atras": 13}, {"periodo": "anio"}],
)
def test_rechaza_periodos_fuera_de_rango(periodo: dict[str, Any], member: Callable[[str], Client]) -> None:
    """Frontera de confianza: solo mes o semana, hasta 12 atrás."""
    response = post(member(Role.ADMIN), URL, {"widgets": [caja("cobrado") | periodo]}, "put")
    assert response.status_code in (400, 422)


def test_serie_mensual_no_va_por_semana(member: Callable[[str], Client]) -> None:
    """La serie son 12 meses: no tiene sentido por semana."""
    widget = caja("serie_mensual", 0, 0, 12, 4) | {"periodo": "semana"}
    assert post(member(Role.ADMIN), URL, {"widgets": [widget]}, "put").status_code == 400


def test_el_preset_clinico_separa_notas_y_tareas() -> None:
    """Inicio del terapeuta: citas, lo que ya pasó, la siguiente sesión, notas y tareas por separado."""
    mi_dia = [c for c in PRESETS[Role.TERAPEUTA] if c["y"] < 8]
    nuevos = ["notas_sin_firmar", "siguiente_sesion", "tareas_vencidas"]
    assert sorted(ids(mi_dia)) == ["citas_hoy", *nuevos, "ya_pasaron"]
    assert "expedientes" not in CATALOGO


def test_la_siguiente_sesion_guarda_su_alcance(member: Callable[[str], Client]) -> None:
    """El ⋮ de «Para la siguiente sesión» elige entre la próxima de hoy o la próxima de cualquier día."""
    client = member(Role.TERAPEUTA)
    proxima = caja("siguiente_sesion", 0, 0, 4, 4) | {"alcance": "proxima"}
    assert post(client, URL, {"widgets": [proxima]}, "put").json()["widgets"] == [proxima]
    # «hoy» es lo de omisión: no se guarda, como «este mes».
    hoy = caja("siguiente_sesion", 0, 0, 4, 4)
    assert post(client, URL, {"widgets": [hoy | {"alcance": "hoy"}]}, "put").json()["widgets"] == [hoy]
    assert post(client, URL, {"widgets": [hoy | {"alcance": "ayer"}]}, "put").status_code == 422


def test_la_migracion_parte_expedientes_en_notas_sin_firmar() -> None:
    """0018: la caja «expedientes» guardada pasa a «notas_sin_firmar» en el mismo lugar."""
    migracion = importlib.import_module("apps.orgs.migrations.0018_panel_expedientes")
    viejo = [caja("citas_hoy", 0, 0, 8, 4), caja("expedientes", 8, 0, 4, 4)]
    nuevo = migracion.renombrar(viejo, "expedientes", "notas_sin_firmar")
    assert nuevo == [caja("citas_hoy", 0, 0, 8, 4), caja("notas_sin_firmar", 8, 0, 4, 4)]
    assert migracion.renombrar(nuevo, "notas_sin_firmar", "expedientes") == viejo
