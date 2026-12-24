import os
import subprocess  # nosec B404
import sys
from pathlib import Path

import pytest
from django.test import Client, override_settings

BACKEND = Path(__file__).resolve().parents[1]
PROD_ENV = {
    "DJANGO_SETTINGS_MODULE": "config.settings.prod",
    "MONALI_SECRET_KEY": "x" * 60 + "-prueba-no-usar-en-produccion",
    "MONALI_ALLOWED_HOSTS": "monali.example.test",
    "MONALI_DATABASE_URL": "sqlite:////tmp/monali-check.sqlite3",
    "MONALI_MASTER_KEY": "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8",
}


def _manage(*args: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    clean = {k: v for k, v in os.environ.items() if not k.startswith(("MONALI_", "DJANGO_"))}
    return subprocess.run(  # noqa: S603  # nosec B603
        [sys.executable, "manage.py", *args],
        cwd=BACKEND,
        env={**clean, **env},
        capture_output=True,
        text=True,
        check=False,
    )


def test_prod_passes_django_deploy_checks() -> None:
    result = _manage("check", "--deploy", "--fail-level", "WARNING", env=PROD_ENV)
    assert result.returncode == 0, result.stdout + result.stderr


def test_prod_without_required_vars_fails_with_clear_message() -> None:
    env = {"DJANGO_SETTINGS_MODULE": "config.settings.prod"}
    result = _manage("check", env=env)
    assert result.returncode != 0
    for var in ("MONALI_SECRET_KEY", "MONALI_ALLOWED_HOSTS", "MONALI_DATABASE_URL", "MONALI_MASTER_KEY"):
        assert result.stderr.count(f"{var}: falta") == 1, result.stderr
    assert "NoneType" not in result.stderr


def test_prod_rejects_short_secret_key() -> None:
    result = _manage("check", env={**PROD_ENV, "MONALI_SECRET_KEY": "corta"})
    assert result.returncode != 0
    assert "MONALI_SECRET_KEY" in result.stderr


def test_whitenoise_serves_spa_index(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<!doctype html><title>Monali</title>")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "app-abc123.js").write_text("console.log(1)")
    with override_settings(WHITENOISE_ROOT=str(tmp_path)):
        # WhiteNoise lee la carpeta al crear el middleware; Client crea uno nuevo.
        response = Client().get("/")
        asset = Client().get("/assets/app-abc123.js")
    assert response.status_code == 200
    assert b"<title>Monali</title>" in b"".join(response.streaming_content)  # type: ignore[attr-defined]
    assert asset.status_code == 200


def test_whitenoise_is_right_after_security_middleware() -> None:
    from django.conf import settings

    middleware = settings.MIDDLEWARE
    # La CSP va antes: así también cubre lo que sirve WhiteNoise (revisión 1-3, BAJA-4).
    assert middleware[:5] == [
        "config.proxy.ForwardedProtoMiddleware",
        "config.csp.ContentSecurityPolicyMiddleware",
        "apps.assessments.middleware.PublicHostMiddleware",  # antes que WhiteNoise: filtra el build también
        "django.middleware.security.SecurityMiddleware",
        "whitenoise.middleware.WhiteNoiseMiddleware",
    ]


@pytest.mark.parametrize("module", ["config.settings.dev", "config.settings.test", "config.settings.prod"])
def test_settings_modules_exist(module: str) -> None:
    assert (BACKEND / (module.replace(".", "/") + ".py")).is_file()


def test_prod_reads_secret_key_from_file(tmp_path: Path) -> None:
    key_file = tmp_path / "secret_key"
    key_file.write_text("y" * 64 + "\n")
    env = {k: v for k, v in PROD_ENV.items() if k != "MONALI_SECRET_KEY"}
    result = _manage("check", env={**env, "MONALI_SECRET_KEY_FILE": str(key_file)})
    assert result.returncode == 0, result.stderr


def test_prod_with_missing_secret_key_file_explains_both_options(tmp_path: Path) -> None:
    env = {k: v for k, v in PROD_ENV.items() if k != "MONALI_SECRET_KEY"}
    result = _manage("check", env={**env, "MONALI_SECRET_KEY_FILE": str(tmp_path / "no-existe")})
    assert result.returncode != 0
    assert "MONALI_SECRET_KEY_FILE" in result.stderr


def test_prod_always_accepts_loopback_for_docker_healthcheck() -> None:
    # El HEALTHCHECK del Dockerfile llama a 127.0.0.1 aunque ALLOWED_HOSTS sea otro dominio.
    code = "from django.conf import settings; print(settings.ALLOWED_HOSTS)"
    result = _manage("shell", "-c", code, env=PROD_ENV)
    assert result.returncode == 0, result.stderr
    assert "'127.0.0.1'" in result.stdout
    assert "'monali.example.test'" in result.stdout


def test_prod_rejects_invalid_trusted_proxy() -> None:
    result = _manage("check", env={**PROD_ENV, "MONALI_PROXIES_CONFIABLES": "172.30.80.0/24, caddy"})
    assert result.returncode != 0
    assert "MONALI_PROXIES_CONFIABLES: 'caddy'" in result.stderr, result.stderr


def test_prod_rejects_an_ai_origin_with_a_path() -> None:
    result = _manage("check", env={**PROD_ENV, "MONALI_IA_NAVEGADOR": "http://localhost:11434/v1"})
    assert result.returncode != 0
    assert "MONALI_IA_NAVEGADOR: 'http://localhost:11434/v1'" in result.stderr, result.stderr


def test_prod_accepts_the_public_url_host_and_origin() -> None:
    code = "from django.conf import settings; print(settings.ALLOWED_HOSTS, settings.CSRF_TRUSTED_ORIGINS)"
    env = {**PROD_ENV, "MONALI_URL_PUBLICA": "https://pruebas.example.test/"}
    result = _manage("shell", "-c", code, env=env)
    assert result.returncode == 0, result.stderr
    assert "'pruebas.example.test'" in result.stdout
    assert "'https://pruebas.example.test'" in result.stdout


@pytest.mark.parametrize("url", ["pruebas.example.test", "ftp://pruebas.example.test", "https://"])
def test_prod_rejects_an_incomplete_public_url(url: str) -> None:
    result = _manage("check", env={**PROD_ENV, "MONALI_URL_PUBLICA": url})
    assert result.returncode != 0
    assert "MONALI_URL_PUBLICA" in result.stderr, result.stderr


@pytest.mark.parametrize(
    ("https", "session", "csrf"),
    [("true", "__Host-sessionid", "__Host-csrftoken"), ("false", "sessionid", "csrftoken")],
)
def test_cookies_use_the_host_prefix_with_https(https: str, session: str, csrf: str) -> None:
    """ASVS B-06 (V3.3.1, V3.3.3): `__Host-` obliga al navegador a exigir Secure, Path=/ y sin
    Domain, así que un subdominio no puede plantarlas. Sin HTTPS el navegador las rechazaría."""
    code = "from django.conf import settings as s; print(s.SESSION_COOKIE_NAME, s.CSRF_COOKIE_NAME)"
    result = _manage("shell", "--no-imports", "-c", code, env={**PROD_ENV, "MONALI_HTTPS": https})
    assert result.stdout.split() == [session, csrf], result.stderr
