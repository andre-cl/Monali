"""Enlaces profundos de la SPA: /pacientes/5 sirve index.html; /api y /health no."""

from collections.abc import Callable
from pathlib import Path

import pytest
from django.test import Client, override_settings

from apps.accounts.models import User
from apps.orgs.models import Organization


@pytest.fixture
def dist(tmp_path: Path) -> Path:
    (tmp_path / "index.html").write_text("<!doctype html><title>Monali</title>")
    return tmp_path


# "/" lo sirve WhiteNoise directamente.
@pytest.mark.parametrize("path", ["/pacientes", "/pacientes/5/expediente", "/acerca"])
def test_deep_links_serve_index(dist: Path, path: str) -> None:
    with override_settings(WHITENOISE_ROOT=str(dist)):
        response = Client().get(path)
    assert response.status_code == 200
    assert b"<title>Monali</title>" in b"".join(response.streaming_content)  # type: ignore[attr-defined]
    assert response["Cache-Control"].startswith("max-age=0")  # siempre la versión nueva


def test_api_and_unknown_files_are_not_swallowed(dist: Path) -> None:
    with override_settings(WHITENOISE_ROOT=str(dist)):
        client = Client()
        assert client.get("/api/no-existe").status_code == 404
        assert client.get("/assets/falta.js").status_code == 404  # un archivo que no está no es una ruta
        assert client.post("/pacientes").status_code == 405


def test_missing_build_is_a_clear_404(tmp_path: Path) -> None:
    with override_settings(WHITENOISE_ROOT=str(tmp_path)):
        assert Client().get("/pacientes").status_code == 404


@pytest.mark.parametrize("path", ["/pacientes", "/api/no-existe"])
def test_every_response_carries_a_content_security_policy(dist: Path, path: str) -> None:
    """Revisión fases 1-3, BAJA-4: la red de seguridad si un día se cuela un XSS."""
    with override_settings(WHITENOISE_ROOT=str(dist)):
        policy = Client().get(path)["Content-Security-Policy"]
    assert "default-src 'self'" in policy
    assert "script-src 'self' 'wasm-unsafe-eval'" in policy
    assert "frame-ancestors 'none'" in policy
    assert "object-src 'none'" in policy


@pytest.mark.parametrize("path", ["/pacientes", "/api/no-existe"])
def test_scripts_never_allow_inline(dist: Path, path: str) -> None:
    """Fase 14: un script inyectado en la página no corre; los estilos en línea sí se permiten."""
    with override_settings(WHITENOISE_ROOT=str(dist)):
        policy = Client().get(path)["Content-Security-Policy"]
    script_src = next(d for d in policy.split(";") if d.strip().startswith("script-src"))
    assert "unsafe-inline" not in script_src
    assert "unsafe-eval'" not in script_src.replace("wasm-unsafe-eval'", "")


@pytest.mark.parametrize("path", ["/pacientes", "/api/no-existe"])
def test_permissions_policy_only_allows_the_microphone_here(dist: Path, path: str) -> None:
    """Fase 14 (ZAP 10063): solo la transcripción (fase 13e) usa un permiso del navegador."""
    with override_settings(WHITENOISE_ROOT=str(dist)):
        policy = Client().get(path)["Permissions-Policy"]
    assert "microphone=(self)" in policy
    assert "camera=()" in policy
    assert "geolocation=()" in policy


def test_static_files_are_not_shared_with_other_sites(dist: Path) -> None:
    """Fase 14 (ZAP 10098): WhiteNoise ya no pone Access-Control-Allow-Origin: *. El widget de
    reservas se carga como script clásico y no lo necesita."""
    (dist / "favicon.svg").write_text("<svg/>")
    with override_settings(WHITENOISE_ROOT=str(dist)):
        response = Client().get("/favicon.svg")
    assert response.status_code == 200
    assert "Access-Control-Allow-Origin" not in response


@pytest.mark.parametrize("path", ["/api/no-existe", "/api/auth/me"])
def test_internal_api_is_never_cached(path: str) -> None:
    """ASVS B-04: nombres y contactos de pacientes no se quedan en la caché del navegador ni de
    un proxy."""
    assert "no-store" in Client().get(path)["Cache-Control"]


def test_public_booking_api_may_be_cached() -> None:
    """La API pública de reservas no lleva datos de pacientes; no se le impone no-store."""
    response = Client().get("/api/public/v1/openapi.json")
    assert response.status_code == 200
    assert "no-store" not in response.get("Cache-Control", "")


@pytest.mark.parametrize("path", ["/api/docs", "/api/openapi.json"])
def test_internal_api_docs_need_a_session(
    path: str,
    make_org: Callable[..., Organization],
    make_member: Callable[..., User],
    login_as: Callable[[User], Client],
) -> None:
    """ASVS B-08 (V13.4.5): el mapa de la API interna no se le da a cualquiera en internet."""
    assert Client().get(path).status_code == 404
    assert login_as(make_member(make_org())).get(path).status_code == 200
