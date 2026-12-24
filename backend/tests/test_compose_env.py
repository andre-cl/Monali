"""Las variables de .env llegan al contenedor de Monali, y lo fijo en los compose gana."""

import json
import os
import re
import shutil
import subprocess  # nosec B404  # solo `docker compose` con argumentos fijos
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
COMPOSE = ["docker-compose.yml", "docker-compose.postgres.yml", "deploy/docker-compose.caddy.yml"]
# Activas o comentadas: `KEY=` o `# KEY=`.
KEY = re.compile(r"^#?\s*([A-Z][A-Z0-9_]*)=", re.MULTILINE)
EXAMPLE_KEYS = KEY.findall((REPO / ".env.example").read_text())
SYNTHETIC = {
    key: {"MONALI_HTTPS": "false", "CADDY_PUERTO_HTTP": "8080", "CADDY_PUERTO_HTTPS": "8443"}.get(
        key, f"valor-{key}"
    )
    for key in EXAMPLE_KEYS
}


DOCKER = shutil.which("docker")


def _docker_compose_missing() -> str | None:
    if not DOCKER:
        return "docker no está instalado"
    version = subprocess.run(  # noqa: S603  # nosec B603
        [DOCKER, "compose", "version"], capture_output=True, check=False
    )
    return None if version.returncode == 0 else "el plugin docker compose no está disponible"


pytestmark = pytest.mark.skipif(
    (motivo := _docker_compose_missing()) is not None, reason=f"{motivo}: no se revisan los compose"
)


@pytest.fixture
def project(tmp_path: Path) -> Path:
    # Copia los compose para no leer ni tocar el .env real de quien corre las pruebas.
    for name in COMPOSE:
        (tmp_path / name).parent.mkdir(exist_ok=True)
        shutil.copy(REPO / name, tmp_path / name)
    return tmp_path


def monali_env(project: Path, *files: str) -> dict[str, str]:
    # Entorno limpio: que ninguna variable del shell se cuele en la interpolación.
    env = {k: v for k, v in os.environ.items() if k in {"PATH", "HOME"} or k.startswith("DOCKER_")}
    args = [arg for name in files for arg in ("-f", name)]
    out = subprocess.run(  # noqa: S603  # nosec B603
        [str(DOCKER), "compose", *args, "config", "--format", "json"],
        cwd=project,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    environment: dict[str, str] = json.loads(out)["services"]["monali"]["environment"]
    return environment


def write_env(project: Path) -> None:
    (project / ".env").write_text("".join(f"{k}={v}\n" for k, v in SYNTHETIC.items()))


def test_every_example_variable_reaches_monali(project: Path) -> None:
    write_env(project)
    env = monali_env(project, "docker-compose.yml")
    expected = {
        k: v for k, v in SYNTHETIC.items() if k.startswith(("MONALI_", "AWS_")) and k != "MONALI_DATABASE_URL"
    }
    assert {k: env.get(k) for k in expected} == expected
    # El compose fija la base de datos: .env no la cambia.
    assert env["MONALI_DATABASE_URL"] == "sqlite:////data/monali.sqlite3"


def test_postgres_compose_still_sets_database(project: Path) -> None:
    write_env(project)
    env = monali_env(project, "docker-compose.yml", "docker-compose.postgres.yml")
    assert env["MONALI_DATABASE_URL"] == ("postgres://monali:valor-POSTGRES_PASSWORD@postgres:5432/monali")


def test_caddy_compose_wins_over_env(project: Path) -> None:
    write_env(project)
    env = monali_env(project, "docker-compose.yml", "deploy/docker-compose.caddy.yml")
    assert env["MONALI_HTTPS"] == "true"
    assert env["MONALI_ALLOWED_HOSTS"] == "valor-MONALI_DOMINIO"
    assert env["MONALI_PROXIES_CONFIABLES"] == "172.30.80.10"


def test_works_without_env_file(project: Path) -> None:
    env = monali_env(project, "docker-compose.yml")
    assert env["MONALI_HTTPS"] == "false"
