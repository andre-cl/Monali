"""Configuración de la IA por organización (fase 13a)."""

from collections.abc import Callable

import pytest
from django.test import Client

from apps.accounts.models import User
from apps.ai import services
from apps.ai.providers import AiError
from apps.audit.models import AuditEvent
from apps.orgs.models import Organization, Role
from tests.conftest import database_contains, post
from tests.notifications.conftest import FakeAPI

pytestmark = pytest.mark.django_db

KEY = "sk-llave-sintetica-de-prueba-0001"  # nosec B105
OLLAMA = {
    "activo": True,
    "proveedor": "openai",
    "base_url": "http://localhost:11434/v1",
    "modelo": "llama3.1",
}


# Ninguna CLI de suscripción instalada; el fixture de abajo lo fija.
CLIS_VIEW = {
    "claude": {"instalada": False, "login": "claude"},
    "codex": {"instalada": False, "login": "codex login --device-auth"},
    "gemini": {"instalada": False, "login": "gemini"},
    "copilot": {"instalada": False, "login": "copilot"},
}


@pytest.fixture(autouse=True)
def _sin_clis(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("apps.ai.services.shutil.which", lambda name: None)


SIN_TRANSCRIPCION = {
    "transcripcion_url": "",
    "transcripcion_modelo": "",
    "transcripcion_llave_guardada": False,
    "transcripcion_local": False,
}


def test_new_install_has_ai_off(admin: Client, org: Organization) -> None:
    assert admin.get("/api/ia").json() == {
        "activo": False,
        "proveedor": "openai",
        "base_url": "",
        "modelo": "",
        "llave_guardada": False,
        "local": False,
        **SIN_TRANSCRIPCION,
        "clis": CLIS_VIEW,
    }
    with pytest.raises(AiError):
        services.provider(org)


def test_saves_local_config_and_key_is_encrypted(admin: Client, org: Organization) -> None:
    res = post(admin, "/api/ia", {**OLLAMA, "llave": KEY}, method="put")
    assert res.status_code == 200
    assert res.json() == {
        **OLLAMA,
        "llave_guardada": True,
        "local": True,
        **SIN_TRANSCRIPCION,
        "clis": CLIS_VIEW,
    }
    assert KEY not in admin.get("/api/ia").content.decode()
    assert database_contains(KEY) == []
    assert services.provider(org).key == KEY
    event = AuditEvent.objects.get(action="ia.configurar")
    assert event.data == {"proveedor": "openai", "activo": True, "local": True}


def test_empty_key_keeps_the_saved_one(admin: Client, org: Organization) -> None:
    post(admin, "/api/ia", {**OLLAMA, "llave": KEY}, method="put")
    post(admin, "/api/ia", {**OLLAMA, "modelo": "qwen2.5"}, method="put")
    assert services.provider(org).key == KEY
    assert services.provider(org).model == "qwen2.5"


@pytest.mark.parametrize(
    ("url", "local"),
    [
        ("http://localhost:11434/v1", True),
        ("http://192.168.1.20:8080/v1", True),
        ("http://ollama:11434/v1", True),  # nombre de servicio de Docker
        ("http://gpu.lan/v1", True),
        ("https://openrouter.ai/api/v1", False),
        ("https://api.anthropic.com", False),
    ],
)
def test_knows_when_the_provider_is_local(url: str, local: bool) -> None:
    assert services.is_local(url) is local


@pytest.mark.parametrize(
    "url",
    ["ftp://localhost/v1", "localhost:11434", "http://api.openai.com/v1", "file:///etc/passwd", ""],
)
def test_rejects_bad_urls_and_plain_http_to_internet(admin: Client, url: str) -> None:
    res = post(admin, "/api/ia", {**OLLAMA, "base_url": url}, method="put")
    assert res.status_code == 422


def test_rejects_unknown_provider(admin: Client) -> None:
    res = post(admin, "/api/ia", {**OLLAMA, "proveedor": "litellm"}, method="put")
    assert res.status_code == 422


def test_standard_mode_needs_deidentification_to_turn_on(
    admin: Client, org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Sin Presidio el servidor no puede quitar datos identificables: no hay IA en modo estándar.
    monkeypatch.setattr("apps.ai.deid.available", lambda: False)
    res = post(admin, "/api/ia", OLLAMA, method="put")
    assert res.status_code == 422
    assert "MONALI_IA" in res.json()["detail"]
    assert post(admin, "/api/ia", {**OLLAMA, "activo": False}, method="put").status_code == 200
    # En E2E desidentifica el navegador.
    org.encryption = Organization.Encryption.E2E
    org.save()
    assert post(admin, "/api/ia", OLLAMA, method="put").status_code == 200


def test_can_save_off_without_url(admin: Client) -> None:
    res = post(admin, "/api/ia", {**OLLAMA, "activo": False, "base_url": ""}, method="put")
    assert res.status_code == 200


def test_connection_test_lists_models(admin: Client, api: FakeAPI) -> None:
    post(admin, "/api/ia", OLLAMA, method="put")
    api.replies["/v1/models"] = {"data": [{"id": "llama3.1"}, {"id": "qwen2.5"}]}
    res = post(admin, "/api/ia/prueba")
    assert res.status_code == 200
    assert res.json() == {"modelos": ["llama3.1", "qwen2.5"]}
    assert AuditEvent.objects.get(action="ia.prueba").data == {"ok": True}


def test_connection_test_needs_ai_on(admin: Client, api: FakeAPI) -> None:
    res = post(admin, "/api/ia/prueba")
    assert res.status_code == 422
    assert api.calls == []


@pytest.mark.parametrize("role", [Role.TERAPEUTA, Role.RECEPCIONISTA, Role.SUPERVISOR, Role.AUDITOR])
def test_only_admin_configures(
    org: Organization, make_member: Callable[..., User], login_as: Callable[[User], Client], role: str
) -> None:
    client = login_as(make_member(org, role))
    assert client.get("/api/ia").status_code == 403
    assert post(client, "/api/ia", OLLAMA, method="put").status_code == 403


def test_subscription_needs_no_url_key_nor_model(
    admin: Client, org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Plan de suscripción: la sesión vive en la CLI; Monali no guarda credencial."""
    monkeypatch.setattr(
        "apps.ai.services.shutil.which", lambda name: "/opt/ia-cli/bin/claude" if name == "claude" else None
    )
    res = post(admin, "/api/ia", {"activo": True, "proveedor": "claude"}, method="put")
    assert res.status_code == 200, res.content
    view = res.json()
    assert (view["proveedor"], view["activo"], view["llave_guardada"]) == ("claude", True, False)
    assert view["clis"]["claude"]["instalada"] is True and view["clis"]["codex"]["instalada"] is False
    p = services.provider(org)
    assert (p.kind, p.base_url, p.model, p.key) == ("claude", "", "", "")
