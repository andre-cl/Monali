from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from unittest import mock

import pytest
from django.core.management import CommandError
from django.test import Client, override_settings
from django_tasks_db.models import DBTaskResult

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.crypto.envelope import CryptoError
from apps.orgs.models import Organization
from apps.orgs.services import setup_token
from apps.transfers import services
from tests.conftest import post

pytestmark = pytest.mark.django_db
FRASE = "frase-sintetica-de-prueba"  # nosec B105


@pytest.fixture
def folder(tmp_path: Path) -> Iterator[Path]:
    with override_settings(RESPALDO_DESTINO=f"file://{tmp_path}/destino"):
        yield tmp_path / "destino"


@pytest.fixture
def admin(
    make_org: Callable[..., Organization],
    make_member: Callable[..., User],
    login_as: Callable[[User], Client],
) -> Client:
    return login_as(make_member(make_org()))


def test_status_set_passphrase_and_enqueue(admin: Client, folder: Path) -> None:
    status = admin.get("/api/respaldos").json()
    assert status == {"destino": f"file://{folder}", "llave": False, "archivos": [], "error": ""}
    assert post(admin, "/api/respaldos").status_code == 409  # sin frase
    assert post(admin, "/api/respaldos/frase", {"frase": "corta"}).status_code == 422
    assert post(admin, "/api/respaldos/frase", {"frase": FRASE}).status_code == 200
    assert admin.get("/api/respaldos").json()["llave"] is True
    assert post(admin, "/api/respaldos").status_code == 202
    assert DBTaskResult.objects.filter(task_path="apps.transfers.tasks.respaldar").count() == 1
    actions = set(AuditEvent.objects.values_list("action", flat=True))
    assert {"respaldo.frase", "respaldo.solicitar"} <= actions
    name = services.create_backup()
    [entry] = admin.get("/api/respaldos").json()["archivos"]
    assert entry["nombre"] == name and entry["tamano"] > 0


def test_status_without_destination_or_unreachable(admin: Client, folder: Path) -> None:
    with override_settings(RESPALDO_DESTINO=""):
        assert admin.get("/api/respaldos").json()["destino"] == ""
    with mock.patch("apps.transfers.destinations.Folder.list", side_effect=OSError("sin red")):
        assert admin.get("/api/respaldos").json()["error"] != ""


def _welcome(path: str, body: dict[str, str]) -> Any:
    return post(Client(), f"/api/respaldos/bienvenida{path}", body)


def test_welcome_restore_needs_token_and_empty_install(
    folder: Path, make_org: Callable[..., Organization]
) -> None:
    services.set_passphrase(FRASE)
    name = services.create_backup()
    assert _welcome("", {"token": "falso"}).status_code == 403
    listing = _welcome("", {"token": setup_token()}).json()
    assert [a["nombre"] for a in listing["archivos"]] == [name]

    body = {"token": setup_token(), "nombre": name, "frase": FRASE}
    with mock.patch.object(services, "restore", side_effect=CryptoError("autenticacion")):
        assert _welcome("/restaurar", body).json()["code"] == "frase"
    with mock.patch.object(services, "restore", side_effect=services.RestoreError("versión nueva")):
        assert _welcome("/restaurar", body).json()["detail"] == "versión nueva"
    with mock.patch.object(services, "restore", side_effect=CommandError("monali.E002 llave maestra")):
        assert "E002" in _welcome("/restaurar", body).json()["detail"]
    assert _welcome("/restaurar", {**body, "nombre": "../x"}).status_code == 422
    with mock.patch.object(services, "restore") as restore:
        assert _welcome("/restaurar", body).status_code == 200
    assert restore.call_args.args[1] == FRASE

    make_org()
    assert _welcome("", {"token": setup_token()}).status_code == 404
    assert _welcome("/restaurar", body).status_code == 404
