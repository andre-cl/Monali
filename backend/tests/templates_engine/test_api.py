"""Plantillas: incluidas, de la organización, versiones de solo inserción y predeterminada."""

from collections.abc import Callable
from typing import Any

import pytest
from django.db import DatabaseError, connection, transaction
from django.test import Client

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.orgs.models import Membership, Organization, Role
from apps.orgs.permissions import MATRIX
from apps.templates_engine.models import Template, TemplateVersion
from apps.templates_engine.services import BUILTIN_DIR, sync_builtin_templates
from config.api import api
from tests.conftest import post

pytestmark = pytest.mark.django_db

YAML = "clave: {clave}\nnombre: {nombre}\ncampos:\n  - id: nota\n    tipo: texto_corto\n    etiqueta: Nota\n"


@pytest.fixture
def org(make_org: Callable[..., Organization]) -> Organization:
    return make_org()


@pytest.fixture
def user(org: Organization, make_member: Callable[..., User]) -> Callable[[str], Client]:
    def make(role: str = Role.TERAPEUTA) -> Client:
        client = Client()
        client.force_login(make_member(org, role))
        return client

    return make


def _create(client: Client, clave: str = "mia", nombre: str = "Mía") -> Any:
    return post(client, "/api/plantillas", {"fuente": YAML.format(clave=clave, nombre=nombre)})


def test_builtin_templates_are_loaded_once_and_versioned_on_change(tmp_path: Any, monkeypatch: Any) -> None:
    builtin = {t.key for t in Template.objects.filter(organization__isnull=True, kind=Template.Kind.NOTA)}
    assert builtin == {"soap", "dap", "birp", "narrativa", "primera_vez"}
    soap = Template.objects.get(organization__isnull=True, key="soap")
    first = soap.versions.get()
    sync_builtin_templates()  # sin cambios: no crea versiones
    assert soap.versions.count() == 1
    # Una versión nueva del archivo crea la versión 2; la 1 sigue igual (las notas viejas la usan).
    for path in BUILTIN_DIR.glob("*.yaml"):
        (tmp_path / path.name).write_text(path.read_text())
    (tmp_path / "soap.yaml").write_text(YAML.format(clave="soap", nombre="SOAP 2"))
    monkeypatch.setattr("apps.templates_engine.services.BUILTIN_DIR", tmp_path)
    sync_builtin_templates()
    assert list(soap.versions.order_by("version").values_list("version", flat=True)) == [1, 2]
    assert TemplateVersion.objects.get(pk=first.pk).source == first.source


def test_sync_skips_until_the_app_is_fully_migrated(monkeypatch: Any) -> None:
    # Tras `migrate templates_engine zero` o `0002` las tablas no tienen la forma de los modelos.
    monkeypatch.setattr(
        "apps.templates_engine.services.MigrationRecorder.applied_migrations", lambda _self: {}
    )
    monkeypatch.setattr(Template.objects, "update_or_create", None)  # si intentara cargar, truena
    sync_builtin_templates()


def test_versions_are_insert_only_even_with_sql(org: Organization) -> None:
    version = TemplateVersion.objects.filter(template__key="dap").get()
    with pytest.raises(ValueError, match="solo inserción"):
        version.save()
    with pytest.raises(ValueError, match="solo inserción"):
        version.delete()
    for sql in ("UPDATE {t} SET source = 'x'", "DELETE FROM {t}"):
        with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as c:
            c.execute(sql.format(t=TemplateVersion._meta.db_table))


def test_list_shows_builtin_and_own_but_not_other_orgs(
    user: Callable[..., Client], make_org: Callable[..., Organization], make_member: Callable[..., User]
) -> None:
    therapist = user()
    other = Client()
    other.force_login(make_member(make_org()))
    assert _create(other, "ajena").status_code == 200
    created = _create(therapist).json()
    assert (created["clave"], created["version"], created["incluida"]) == ("mia", 1, False)
    listed = {t["clave"]: t for t in therapist.get("/api/plantillas").json()}
    assert set(listed) == {"soap", "dap", "birp", "narrativa", "primera_vez", "mia"}
    assert listed["soap"]["nombre"] == {"es": "SOAP", "en": "SOAP"} and listed["soap"]["incluida"]
    other_id = Template.objects.get(key="ajena").pk
    assert therapist.get(f"/api/plantillas/{other_id}").status_code == 404
    assert AuditEvent.objects.filter(action="plantillas.alta").count() == 2


def test_invalid_yaml_returns_every_error_with_its_line(user: Callable[..., Client]) -> None:
    therapist = user()
    bad = "clave: x\nnombre: X\ncampos:\n  - id: a\n    etiqueta: A\n"
    bad += "  - id: b\n    tipo: nada\n    etiqueta: B\n"
    for url in ("/api/plantillas/validar", "/api/plantillas"):
        response = post(therapist, url, {"fuente": bad})
        assert response.status_code == 400
        assert response.json()["code"] == "plantilla"
        assert [e["linea"] for e in response.json()["errores"]] == [4, 7]
    assert (
        post(therapist, "/api/plantillas/validar", {"fuente": YAML.format(clave="x", nombre="X")}).json()[
            "definicion"
        ]["clave"]
        == "x"
    )
    assert not Template.objects.filter(key="x").exists()


def test_builder_sends_a_definition_and_it_is_kept_as_yaml(user: Callable[..., Client]) -> None:
    therapist = user()
    definition = {
        "clave": "forma",
        "nombre": "Forma",
        "campos": [
            {
                "id": "c1",
                "tipo": "seleccion",
                "etiqueta": "Ánimo",
                "opciones": [{"valor": "o1", "etiqueta": "Bien"}],
            }
        ],
    }
    created = post(therapist, "/api/plantillas", {"definicion": definition}).json()
    assert created["definicion"] == definition and "etiqueta: Ánimo" in created["fuente"]
    definition["nombre"] = "Forma 2"
    v2 = post(therapist, f"/api/plantillas/{created['id']}/versiones", {"definicion": definition}).json()
    assert v2["version"] == 2 and "nombre: Forma 2" in v2["fuente"]
    consent = {
        "clave": "acepto",
        "nombre": "Acepto",
        "tipo": "tratamiento",
        "texto": "Yo, {{paciente}}, acepto.",
    }
    out = post(therapist, "/api/plantillas?tipo=consentimiento", {"definicion": consent}).json()
    assert out["definicion"] == consent
    bad = post(therapist, "/api/plantillas", {"definicion": {"clave": "x", "nombre": "X", "campos": []}})
    assert bad.status_code == 400 and bad.json()["errores"]
    assert post(therapist, "/api/plantillas/validar", {}).status_code == 400  # ni fuente ni definición


def test_new_version_keeps_old_one_and_key_cannot_change(user: Callable[..., Client]) -> None:
    therapist = user()
    tid = _create(therapist).json()["id"]
    url = f"/api/plantillas/{tid}/versiones"
    assert post(therapist, url, {"fuente": YAML.format(clave="otra", nombre="X")}).json()["code"] == "clave"
    v2 = post(therapist, url, {"fuente": YAML.format(clave="mia", nombre="Mía 2")}).json()
    assert v2["version"] == 2 and v2["definicion"]["nombre"] == "Mía 2"
    v1 = therapist.get(f"/api/plantillas/{tid}/versiones/1").json()
    assert v1["definicion"]["nombre"] == "Mía" and "Mía\n" in v1["fuente"]
    assert therapist.get(f"/api/plantillas/{tid}").json()["version"] == 2
    assert therapist.get(f"/api/plantillas/{tid}/versiones/9").status_code == 404
    assert _create(therapist).status_code == 409  # clave repetida en la organización
    assert _create(therapist, "soap").status_code == 409  # o igual a una incluida


def test_builtin_templates_cannot_be_edited_or_archived(user: Callable[..., Client]) -> None:
    therapist = user()
    soap = Template.objects.get(organization__isnull=True, key="soap").pk
    body = {"fuente": YAML.format(clave="soap", nombre="X")}
    assert post(therapist, f"/api/plantillas/{soap}/versiones", body).status_code == 403
    assert post(therapist, f"/api/plantillas/{soap}", {"archivada": True}, "patch").status_code == 403


def test_archive_hides_from_list_but_keeps_versions(user: Callable[..., Client]) -> None:
    therapist = user()
    tid = _create(therapist).json()["id"]
    assert post(therapist, f"/api/plantillas/{tid}", {"archivada": True}, "patch").json()["archivada"]
    assert "mia" not in {t["clave"] for t in therapist.get("/api/plantillas").json()}
    assert "mia" in {t["clave"] for t in therapist.get("/api/plantillas?archivadas=true").json()}
    assert therapist.get(f"/api/plantillas/{tid}/versiones/1").status_code == 200
    assert (
        post(therapist, f"/api/plantillas/{tid}", {"archivada": False}, "patch").json()["archivada"] is False
    )


def test_default_template_per_member(org: Organization, user: Callable[..., Client]) -> None:
    therapist = user()
    soap = Template.objects.get(organization__isnull=True, key="soap").pk
    assert post(therapist, "/api/plantillas/predeterminada", {"plantilla": soap}, "put").status_code == 200
    listed = {t["clave"]: t["predeterminada"] for t in therapist.get("/api/plantillas").json()}
    assert listed["soap"] and not listed["dap"]
    assert Membership.unscoped.filter(default_template_id=soap).count() == 1
    assert post(therapist, "/api/plantillas/predeterminada", {"plantilla": None}, "put").status_code == 200
    assert not Membership.unscoped.filter(default_template_id=soap).exists()
    assert post(therapist, "/api/plantillas/predeterminada", {"plantilla": 999999}, "put").status_code == 404


def test_without_choice_one_builtin_is_marked_default(user: Callable[..., Client]) -> None:
    """Sin elección propia, la lista marca la misma plantilla que usará la nota nueva."""
    listed = user().get("/api/plantillas").json()
    marked = [t for t in listed if t["predeterminada"]]
    assert len(marked) == 1 and marked[0]["incluida"]
    assert marked[0]["clave"] == min(t["clave"] for t in listed if t["incluida"])


def test_supervisor_reads_receptionist_gets_403_everywhere(user: Callable[..., Client]) -> None:
    supervisor, receptionist = user(Role.SUPERVISOR), user(Role.RECEPCIONISTA)
    assert supervisor.get("/api/plantillas").status_code == 200
    assert _create(supervisor).status_code == 403
    operations = [
        view.operations
        for bound in api._get_bound_routers()
        if bound.prefix.strip("/") == "plantillas"
        for view in bound.path_operations.values()
    ]
    actions = {
        getattr(op.view_func, "_monali_permission").removeprefix("requires:")  # noqa: B009
        for ops in operations
        for op in ops
    }
    assert actions == {"plantillas.ver", "plantillas.editar"}
    assert all(Role.RECEPCIONISTA not in MATRIX[a] for a in actions)
    assert receptionist.get("/api/plantillas").status_code == 403
    assert receptionist.get("/api/plantillas/1").status_code == 403
