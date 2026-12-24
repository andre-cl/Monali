"""Puerta de la fase 7: respaldar → borrar todo → restaurar deja los datos idénticos.

Corre `manage.py` en subprocesos con una base propia: reemplazar la base de las pruebas en
este proceso no se puede deshacer (los triggers impiden limpiarla). Con
MONALI_DATABASE_URL=postgres://… (make test-pg) usa una base temporal en ese servidor.
"""

import hashlib
import os
import subprocess  # nosec B404
import sys
import uuid
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest

BACKEND = Path(__file__).resolve().parents[2]
FRASE = "frase-sintetica-de-prueba"  # nosec B105
MASTER_KEY = "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8"  # bytes(range(32)), la de las pruebas
FIXTURE = Path(__file__).parent / "v0_6.monali-respaldo"

# Se ejecuta en el subproceso: hash de todas las tablas (filas ordenadas) y de los adjuntos.
_HASH = """
import hashlib, os
from django.conf import settings
from django.db import connection
h = hashlib.sha256()
with connection.cursor() as cur:
    for table in sorted(connection.introspection.table_names()):
        cur.execute(f"SELECT * FROM {connection.ops.quote_name(table)}")
        cols = [c[0] for c in cur.description]
        rows = [dict(zip(cols, r)) for r in cur.fetchall()]
        rows = [r for r in rows if r.get("action") != "respaldo.restaurar"]
        h.update(table.encode() + b"".join(sorted(repr(sorted(r.items())).encode() for r in rows)))
for root, _, files in sorted(os.walk(settings.ADJUNTOS_DIR)):
    for name in sorted(files):
        path = os.path.join(root, name)
        h.update(os.path.relpath(path, settings.ADJUNTOS_DIR).encode() + open(path, "rb").read())
print(h.hexdigest())
"""


class Install:
    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        base = os.environ.get("MONALI_DATABASE_URL", "")
        self.pg = base.startswith("postgres")
        if self.pg:
            self.admin_url = base
            self.name = f"monali_respaldo_{uuid.uuid4().hex[:8]}"
            self.url = base.rsplit("/", 1)[0] + "/" + self.name
        else:
            self.url = f"sqlite:///{tmp}/monali.sqlite3"
        self.adjuntos = tmp / "adjuntos"
        self.env = {
            **{k: v for k, v in os.environ.items() if not k.startswith(("MONALI_", "DJANGO_"))},
            "DJANGO_SETTINGS_MODULE": "config.settings.prod",
            "MONALI_SECRET_KEY": "x" * 60 + "-prueba-no-usar-en-produccion",
            "MONALI_ALLOWED_HOSTS": "localhost",
            "MONALI_DATABASE_URL": self.url,
            "MONALI_MASTER_KEY": MASTER_KEY,
            "MONALI_ADJUNTOS_DIR": str(self.adjuntos),
            "MONALI_RESPALDO_DESTINO": f"file://{tmp}/destino",
            "MONALI_INIT_PASSWORD": "clave-sintetica-de-prueba-123",
        }
        (tmp / "frase").write_text(FRASE)

    def manage(self, *args: str, ok: bool = True) -> str:
        result = subprocess.run(  # noqa: S603  # nosec B603
            [sys.executable, "manage.py", *args],
            cwd=BACKEND,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert (result.returncode == 0) is ok, result.stdout + result.stderr
        return result.stdout + ("" if ok else result.stderr)

    def _admin(self, sql: str) -> None:
        with psycopg.connect(self.admin_url, autocommit=True) as conn:
            conn.execute(sql)

    def wipe(self) -> None:
        """Borra todo: la base y los adjuntos. Luego queda como un contenedor nuevo (migrate)."""
        if self.pg:
            self._admin(f'DROP DATABASE IF EXISTS "{self.name}"')
            self._admin(f'CREATE DATABASE "{self.name}"')
        else:
            for suffix in ("", "-wal", "-shm"):
                Path(f"{self.tmp}/monali.sqlite3{suffix}").unlink(missing_ok=True)
        if self.adjuntos.exists():
            for path in sorted(self.adjuntos.rglob("*"), reverse=True):
                path.rmdir() if path.is_dir() else path.unlink()
        self.manage("migrate", "--noinput")

    def content_hash(self) -> str:
        return self.manage("shell", "--no-imports", "-c", _HASH).strip()

    def drop(self) -> None:
        if self.pg:
            self._admin(f'DROP DATABASE IF EXISTS "{self.name}"')


@pytest.fixture
def install(tmp_path: Path) -> Iterator[Install]:
    inst = Install(tmp_path)
    inst.wipe()
    yield inst
    inst.drop()


def _first_install(install: Install) -> None:
    install.manage("monali_init", "--organizacion", "Consultorio Sintético", "--email", "admin@example.test")
    setter = f"from apps.transfers.services import set_passphrase; set_passphrase('{FRASE}')"
    install.manage("shell", "--no-imports", "-c", setter)


def test_backup_wipe_restore_leaves_identical_data(install: Install) -> None:
    _first_install(install)
    install.manage("monali_seed", "--pacientes", "5", "--semilla", "7", "--si-en-produccion")
    (install.adjuntos / "ab").mkdir(parents=True, exist_ok=True)
    (install.adjuntos / "ab" / "anexo.bin").write_bytes(hashlib.sha256(b"anexo cifrado").digest())
    before = install.content_hash()

    install.manage("monali_respaldar")
    [name] = install.manage("monali_restaurar", "--listar").split("\t")[:1]
    install.wipe()
    assert install.content_hash() != before

    install.manage("monali_restaurar", name, "--frase-archivo", str(install.tmp / "frase"))
    assert install.content_hash() == before
    assert "íntegra" in install.manage("monali_verify_audit")


def test_restore_with_another_master_key_fails_clearly(install: Install) -> None:
    _first_install(install)
    install.manage("monali_respaldar")
    [name] = install.manage("monali_restaurar", "--listar").split("\t")[:1]
    install.env["MONALI_MASTER_KEY"] = "AQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQE"  # otra llave
    install.wipe()
    out = install.manage("monali_restaurar", name, "--frase-archivo", str(install.tmp / "frase"), ok=False)
    # La firma del respaldo es de la otra llave maestra: se detiene antes de tocar la base.
    assert "llave maestra" in out and "restaurado" not in out


@pytest.mark.skipif(
    os.environ.get("MONALI_DATABASE_URL", "").startswith("postgres"),
    reason="el respaldo de v0.6 es de SQLite",
)
def test_backup_from_previous_version_restores(install: Install) -> None:
    install.manage("monali_restaurar", str(FIXTURE), "--frase-archivo", str(install.tmp / "frase"))
    # migrate aplicó lo que v0.6 no tenía (la cédula de 7a) sobre los datos viejos.
    out = install.manage(
        "shell",
        "--no-imports",
        "-c",
        "from apps.accounts.models import User; from apps.patients.models import Patient; "
        "print(User.objects.filter(professional_id='').count(), Patient._base_manager.count())",
    )
    users, patients = map(int, out.split())
    assert users >= 1 and patients >= 1
    assert "íntegra" in install.manage("monali_verify_audit")
