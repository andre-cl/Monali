"""Pruebas personalizadas (fase 8d): el constructor manda JSON, el servidor lo vuelve YAML,
lo valida con el mismo motor y lo versiona como las plantillas de nota."""

from collections.abc import Callable
from typing import Any

import pytest
import yaml
from django.test import Client

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.orgs.models import Organization, Role
from apps.templates_engine.models import Template
from tests.conftest import post

pytestmark = pytest.mark.django_db


def definition(clave: str = "animo_semanal", nombre: str = "Ánimo semanal") -> dict[str, Any]:
    return {
        "clave": clave,
        "nombre": nombre,
        "opciones": [{"valor": 0, "etiqueta": "No"}, {"valor": 1, "etiqueta": "Sí"}],
        "reactivos": [
            {"id": "p1", "texto": "¿Dormiste bien?"},
            {"id": "p2", "texto": "¿Qué te preocupa?", "tipo": "texto"},
        ],
        "escalas": [{"id": "total", "nombre": "Total"}],
    }


@pytest.fixture
def org(make_org: Callable[..., Organization]) -> Organization:
    return make_org()


@pytest.fixture
def user(org: Organization, make_member: Callable[..., User]) -> Callable[..., Client]:
    def make(role: str = Role.TERAPEUTA, other: Organization | None = None) -> Client:
        client = Client()
        client.force_login(make_member(other or org, role))
        return client

    return make


def test_create_lists_and_reads_back(user: Callable[..., Client]) -> None:
    client = user()
    response = post(client, "/api/pruebas", {"definicion": definition()})
    assert response.status_code == 200, response.json()
    out = response.json()
    assert (out["clave"], out["version"], out["incluida"]) == ("animo_semanal", 1, False)
    # El YAML guardado es legible (acentos tal cual) y dice lo mismo que la definición.
    template = Template.objects.get(pk=out["id"])
    source = template.versions.get().source
    assert "Ánimo semanal" in source
    assert yaml.safe_load(source) == definition()
    listed = {p["clave"]: p for p in client.get("/api/pruebas").json()}
    assert listed["animo_semanal"]["incluida"] is False
    assert listed["phq9"]["incluida"] is True
    assert "licencia" not in listed["animo_semanal"]
    assert AuditEvent.objects.filter(action="pruebas.alta").count() == 1


def test_invalid_definition_returns_the_errors(user: Callable[..., Client]) -> None:
    bad = definition()
    bad["escalas"][0]["reactivos"] = ["p2"]
    response = post(user(), "/api/pruebas", {"definicion": bad})
    assert response.status_code == 400
    assert "'p2' no se califica" in response.json()["errores"][0]["mensaje"]


@pytest.mark.parametrize("clave", ["phq9", "soap"])
def test_key_taken_by_a_builtin_test_or_note_template(user: Callable[..., Client], clave: str) -> None:
    assert post(user(), "/api/pruebas", {"definicion": definition(clave=clave)}).status_code == 409


def test_new_version_keeps_the_old_one(user: Callable[..., Client]) -> None:
    client = user()
    created = post(client, "/api/pruebas", {"definicion": definition()}).json()
    changed = definition(nombre="Ánimo de la semana")
    response = post(client, f"/api/pruebas/{created['id']}/versiones", {"definicion": changed})
    assert response.json()["version"] == 2
    v1 = client.get(f"/api/pruebas/{created['id']}/versiones/1").json()
    assert v1["definicion"]["nombre"] == "Ánimo semanal"
    other_key = post(
        client, f"/api/pruebas/{created['id']}/versiones", {"definicion": definition(clave="otra")}
    )
    assert other_key.status_code == 400


def test_builtin_tests_are_not_edited(user: Callable[..., Client]) -> None:
    phq9 = Template.objects.get(key="phq9")
    response = post(user(), f"/api/pruebas/{phq9.pk}/versiones", {"definicion": definition(clave="phq9")})
    assert response.status_code == 403
    assert post(user(), f"/api/pruebas/{phq9.pk}", {"archivada": True}, "patch").status_code == 403


def test_archive_hides_it_until_restored(user: Callable[..., Client]) -> None:
    client = user()
    created = post(client, "/api/pruebas", {"definicion": definition()}).json()
    assert post(client, f"/api/pruebas/{created['id']}", {"archivada": True}, "patch").status_code == 200
    assert "animo_semanal" not in {p["clave"] for p in client.get("/api/pruebas").json()}
    archived = client.get("/api/pruebas?archivadas=true").json()
    assert [p["clave"] for p in archived] == ["animo_semanal"]
    # Los resultados ya aplicados se siguen leyendo con su versión.
    assert client.get(f"/api/pruebas/{created['id']}/versiones/1").status_code == 200
    post(client, f"/api/pruebas/{created['id']}", {"archivada": False}, "patch")
    assert "animo_semanal" in {p["clave"] for p in client.get("/api/pruebas").json()}


def test_supervisor_reads_but_does_not_create(user: Callable[..., Client]) -> None:
    assert post(user(Role.SUPERVISOR), "/api/pruebas", {"definicion": definition()}).status_code == 403


def test_another_organization_never_sees_it(
    user: Callable[..., Client], make_org: Callable[..., Organization]
) -> None:
    created = post(user(), "/api/pruebas", {"definicion": definition()}).json()
    stranger = user(other=make_org())
    assert "animo_semanal" not in {p["clave"] for p in stranger.get("/api/pruebas").json()}
    assert stranger.get(f"/api/pruebas/{created['id']}/versiones/1").status_code == 404
    # La misma clave sí está libre en otra organización.
    assert post(stranger, "/api/pruebas", {"definicion": definition()}).status_code == 200


def test_get_returns_the_latest_version_even_archived(user: Callable[..., Client]) -> None:
    client = user(Role.ADMIN)
    created = post(client, "/api/pruebas", {"definicion": definition()}).json()
    post(client, f"/api/pruebas/{created['id']}/versiones", {"definicion": definition(nombre="Otra")})
    post(client, f"/api/pruebas/{created['id']}", {"archivada": True}, "patch")
    out = client.get(f"/api/pruebas/{created['id']}").json()
    assert (out["version"], out["archivada"], out["definicion"]["nombre"]) == (2, True, "Otra")
    assert "nombre: Otra" in out["fuente"]
    phq9 = Template.objects.get(key="phq9")
    assert client.get(f"/api/pruebas/{phq9.pk}").json()["incluida"] is True
    assert client.get("/api/pruebas/999999").status_code == 404
