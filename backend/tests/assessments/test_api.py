"""/api/pruebas: las incluidas se cargan con su licencia y no se mezclan con las plantillas de nota."""

from collections.abc import Callable

import pytest
from django.test import Client

from apps.accounts.models import User
from apps.orgs.models import Organization, Role
from apps.templates_engine.models import Template
from apps.templates_engine.services import sync_builtin_templates

pytestmark = pytest.mark.django_db


@pytest.fixture
def client_as(
    make_org: Callable[..., Organization], make_member: Callable[..., User]
) -> Callable[[str], Client]:
    org = make_org()

    def make(role: str = Role.TERAPEUTA) -> Client:
        client = Client()
        client.force_login(make_member(org, role))
        return client

    return make


def test_builtin_assessments_are_loaded_as_assessments() -> None:
    keys = set(Template.objects.filter(kind=Template.Kind.PRUEBA).values_list("key", flat=True))
    assert keys == {"phq9", "gad7", "pcl5"}


def test_list_shows_assessments_with_license(client_as: Callable[[str], Client]) -> None:
    response = client_as(Role.TERAPEUTA).get("/api/pruebas")
    assert response.status_code == 200
    by_key = {p["clave"]: p for p in response.json()}
    assert set(by_key) == {"phq9", "gad7", "pcl5"}
    assert by_key["pcl5"]["licencia"]["tipo"] == "dominio_publico"
    assert by_key["phq9"]["version"] == 1


def test_get_version_returns_the_definition(client_as: Callable[[str], Client]) -> None:
    client = client_as(Role.SUPERVISOR)
    phq9 = next(p for p in client.get("/api/pruebas").json() if p["clave"] == "phq9")
    response = client.get(f"/api/pruebas/{phq9['id']}/versiones/1")
    assert response.status_code == 200
    assert len(response.json()["definicion"]["reactivos"]) == 9
    assert client.get(f"/api/pruebas/{phq9['id']}/versiones/99").status_code == 404


def test_assessments_are_not_note_templates(client_as: Callable[[str], Client]) -> None:
    client = client_as(Role.TERAPEUTA)
    keys = {t["clave"] for t in client.get("/api/plantillas").json()}
    assert not keys & {"phq9", "gad7", "pcl5"}
    phq9 = Template.objects.get(key="phq9")
    assert client.get(f"/api/plantillas/{phq9.pk}").status_code == 404
    note = Template.objects.get(key="soap")
    assert client.get(f"/api/pruebas/{note.pk}/versiones/1").status_code == 404


@pytest.mark.parametrize("role", [Role.RECEPCIONISTA, Role.AUDITOR])
def test_roles_without_clinical_access_are_denied(client_as: Callable[[str], Client], role: str) -> None:
    assert client_as(role).get("/api/pruebas").status_code == 403


def test_sync_restores_the_kind_after_a_migration_round_trip() -> None:
    # Revertir templates_engine/0003 borra la columna; al reaplicarla todas vuelven como "nota".
    Template.objects.filter(key="phq9").update(kind=Template.Kind.NOTA)
    sync_builtin_templates()
    assert Template.objects.get(key="phq9").kind == Template.Kind.PRUEBA


def test_a_bundled_assessment_without_license_does_not_load(
    tmp_path: "pytest.TempPathFactory", monkeypatch: pytest.MonkeyPatch
) -> None:
    """El esquema ya no exige licencia (una prueba propia no la lleva); la carga de las incluidas sí."""
    from apps.templates_engine import services
    from apps.templates_engine.validation import TemplateError

    (tmp_path / "sin.yaml").write_text(  # type: ignore[operator]
        "clave: sin\nnombre: Sin licencia\nreactivos:\n  - {id: r1, texto: Uno, tipo: texto}\n"
    )
    monkeypatch.setattr(services, "ASSESSMENTS_DIR", tmp_path)
    with pytest.raises(TemplateError, match="falta 'licencia'"):
        sync_builtin_templates()
    assert not Template.objects.filter(key="sin").exists()
