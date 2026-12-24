"""Respaldar y restaurar la instalación completa: base de datos + adjuntos.

Restaurar reemplaza la base entera en vez de vaciarla: la bitácora y las notas firmadas
tienen triggers que impiden borrar sus filas, pero no impiden reemplazar el archivo de SQLite
ni borrar el esquema de PostgreSQL. Por eso solo se restaura en una instalación sin
organización: nunca se pisa una instalación en uso.

La llave maestra del servidor NO va en el respaldo. Si se restaura con otra, el check
monali.E002 detiene `migrate` con un mensaje que lo explica.
"""

import datetime as dt
import io
import json
import os
import shutil
import sqlite3
import subprocess  # nosec B404: solo pg_dump, pg_restore y psql con argumentos fijos
import tarfile
import tempfile
from contextlib import closing
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

from django.conf import settings
from django.core.management import call_command
from django.db import DatabaseError, connection
from django.db.migrations.loader import MigrationLoader
from django.db.migrations.recorder import MigrationRecorder
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.audit.services import broken_event, record
from apps.crypto.backup import decrypt_stream, encrypt_stream, new_key
from apps.crypto.envelope import CryptoError
from apps.orgs.models import Organization
from apps.transfers.destinations import SUFFIX, destination
from apps.transfers.models import BackupKey

FORMAT = 1
MIN_PASSPHRASE = 12
_DB_FILE = {"sqlite": "base.sqlite3", "postgresql": "base.pgdump"}
_DUE_HOURS = 23


class NotConfiguredError(Exception):
    pass


class RestoreError(Exception):
    pass


def set_passphrase(frase: str) -> None:
    if len(frase) < MIN_PASSPHRASE:
        raise ValueError(_("La frase debe tener al menos %(n)s caracteres.") % {"n": MIN_PASSPHRASE})
    BackupKey.objects.create(key=new_key(frase))


def current_key() -> bytes | None:
    last = BackupKey.objects.last()
    return bytes(last.key) if last else None


def _org_id() -> int | None:
    return Organization.objects.values_list("pk", flat=True).first()


def _app_version() -> str:
    try:
        return version("monali")
    except PackageNotFoundError:
        return "dev"


def manifest() -> dict[str, Any]:
    applied: dict[str, str] = {}
    for app, name in MigrationRecorder(connection).applied_migrations():
        applied[app] = max(applied.get(app, name), name)
    return {
        "formato": FORMAT,
        "motor": connection.vendor,
        "version": _app_version(),
        "creado": timezone.now().isoformat(),
        "base": _DB_FILE[connection.vendor],
        "migraciones": applied,
    }


def check_manifest(data: dict[str, Any]) -> None:
    if data.get("formato") != FORMAT:
        raise RestoreError(_("Este respaldo tiene un formato que esta versión de Monali no conoce."))
    if data.get("motor") != connection.vendor:
        raise RestoreError(
            _("Este respaldo es de otra base de datos (%(motor)s); esta instalación usa %(actual)s.")
            % {"motor": data.get("motor"), "actual": connection.vendor}
        )
    known = MigrationLoader(None, ignore_no_migrations=True).disk_migrations
    if any((app, name) not in known for app, name in data.get("migraciones", {}).items()):
        raise RestoreError(
            _("Este respaldo es de una versión más nueva de Monali. Actualiza antes de restaurar.")
        )


def _pg_env() -> dict[str, str]:
    db = connection.settings_dict
    extra = {
        "PGHOST": db["HOST"],
        "PGPORT": str(db["PORT"]),
        "PGUSER": db["USER"],
        "PGPASSWORD": db["PASSWORD"],
    }
    return os.environ | {k: v for k, v in extra.items() if v} | {"PGDATABASE": db["NAME"]}


def _dump_database(path: Path) -> None:
    if connection.vendor == "sqlite":
        # Conexión propia al archivo: copia lo confirmado sin tocar la transacción de Django.
        with (
            closing(sqlite3.connect(connection.settings_dict["NAME"])) as source,
            closing(sqlite3.connect(path)) as target,
        ):
            source.backup(target)
    else:
        subprocess.run(  # noqa: S603  # nosec B603 B607
            ["pg_dump", "--format=custom", "--no-owner", "--no-acl", f"--file={path}"],  # noqa: S607
            env=_pg_env(),
            check=True,
        )


def _pg_restore(path: Path) -> None:
    """pg_restore → SQL → psql, en flujo y en una sola transacción.

    No se usa `pg_restore --dbname` directo: pg_restore 17+ escribe `SET transaction_timeout`,
    que un servidor 16 no conoce, y la imagen trae pg_restore 17 aunque el servidor sea 16."""
    env = _pg_env()
    script = subprocess.Popen(  # noqa: S603  # nosec B603 B607
        ["pg_restore", "--no-owner", "--no-acl", "--file=-", str(path)],  # noqa: S607
        stdout=subprocess.PIPE,
        env=env,
    )
    load = subprocess.Popen(  # nosec B603 B607
        ["psql", "--quiet", "--no-psqlrc", "--set=ON_ERROR_STOP=1", "--single-transaction"],  # noqa: S607
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        env=env,
    )
    assert script.stdout is not None and load.stdin is not None  # noqa: S101  # nosec B101  # PIPE
    try:
        for line in script.stdout:
            if not line.startswith(b"SET transaction_timeout"):
                load.stdin.write(line)
    except BrokenPipeError:
        pass  # psql se detuvo por un error: su código de salida lo dice abajo
    finally:
        load.stdin.close()
        script.stdout.close()  # si psql se detuvo, pg_restore recibe SIGPIPE y no se queda colgado
    for proc in (load, script):
        if proc.wait():
            raise subprocess.CalledProcessError(proc.returncode, proc.args)


def _load_database(path: Path) -> None:
    if connection.vendor == "sqlite":
        connection.close()
        with (
            closing(sqlite3.connect(path)) as source,
            closing(sqlite3.connect(connection.settings_dict["NAME"])) as target,
        ):
            source.backup(target)  # reemplaza todo, esquema y triggers incluidos
    else:
        # Un esquema limpio: así no quedan tablas de una versión más nueva que el respaldo.
        with connection.cursor() as cursor:
            cursor.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
        connection.close()
        _pg_restore(path)
    connection.close()


def create_backup(actor_id: int | None = None) -> str:
    """Respalda en el destino configurado y aplica la retención. Devuelve el nombre del archivo."""
    key, dest = current_key(), destination()
    if key is None or dest is None:
        raise NotConfiguredError(_("Configura un destino y una frase de respaldo."))
    name = timezone.now().strftime("monali-%Y%m%d-%H%M%S-%f") + SUFFIX
    try:
        with tempfile.TemporaryDirectory(prefix="monali-respaldo-") as tmp:
            work = Path(tmp)
            info = manifest()
            _dump_database(work / info["base"])
            # shortcut: el tar pasa por un archivo temporal (el doble de espacio en disco);
            # cambiar a un pipe si los respaldos crecen a varios GB. El volcado de la base
            # también queda en claro aquí; si el proceso muere a la mitad, el entrypoint borra
            # estos temporales al volver a arrancar.
            with tarfile.open(work / "plano.tar", "w:gz") as tar:
                data = json.dumps(info, indent=2).encode()
                entry = tarfile.TarInfo("manifiesto.json")
                entry.size = len(data)
                tar.addfile(entry, fileobj=io.BytesIO(data))
                tar.add(work / info["base"], arcname=info["base"])
                if Path(settings.ADJUNTOS_DIR).is_dir():
                    tar.add(settings.ADJUNTOS_DIR, arcname="adjuntos")
            with (work / "plano.tar").open("rb") as src, (work / name).open("wb") as out:
                encrypt_stream(src, out, key)
            size = (work / name).stat().st_size
            dest.put(work / name, name)
        old = sorted(e.nombre for e in dest.list())[: -settings.RESPALDO_CONSERVAR]
        for stale in old:
            dest.delete(stale)
    except Exception as error:
        record(
            "respaldo.error",
            actor_id=actor_id,
            organization_id=_org_id(),
            data={"error": type(error).__name__},
        )
        raise
    record(
        "respaldo.crear",
        actor_id=actor_id,
        organization_id=_org_id(),
        data={"nombre": name, "bytes": size, "borrados": old},
    )
    return name


def due() -> bool:
    """¿Toca el respaldo programado? Sí, si hay destino y frase y el último tiene más de 23 h."""
    dest = destination()
    if dest is None or current_key() is None:
        return False
    newest = max((e.fecha for e in dest.list()), default=None)
    return newest is None or timezone.now() - newest > dt.timedelta(hours=_DUE_HOURS)


def installed() -> bool:
    try:
        return Organization.objects.exists()
    except DatabaseError:  # sin tablas: base recién creada
        return False


def fetch(name: str, path: Path) -> None:
    dest = destination()
    if dest is None:
        raise NotConfiguredError(_("No hay un destino de respaldos configurado."))
    dest.get(name, path)


def crypto_message(exc: CryptoError) -> str:
    """Lo que se le dice a quien restaura cuando el archivo no abre."""
    if exc.code == "version_desconocida":
        return _("Este respaldo es de un formato anterior sin firma y ya no se acepta. Crea uno nuevo.")
    if exc.code == "firma":
        return _("Este respaldo no lo creó una instalación con tu llave maestra; no se restaura.")
    return _("La frase no es correcta o el archivo está dañado.")


def restore(path: Path, frase: str) -> None:
    """Restaura en una instalación sin organización. Lanza RestoreError o CryptoError."""
    if installed():
        raise RestoreError(_("Esta instalación ya tiene datos; solo se restaura en una instalación nueva."))
    with tempfile.TemporaryDirectory(prefix="monali-restaurar-") as tmp:
        work = Path(tmp)
        with path.open("rb") as src, (work / "plano.tar").open("wb") as out:
            decrypt_stream(src, out, frase)
        with tarfile.open(work / "plano.tar") as tar:
            tar.extractall(work / "x", filter="data")
        info = json.loads((work / "x" / "manifiesto.json").read_text())
        check_manifest(info)
        _load_database(work / "x" / Path(info["base"]).name)
        if (work / "x" / "adjuntos").is_dir():
            shutil.copytree(work / "x" / "adjuntos", settings.ADJUNTOS_DIR, dirs_exist_ok=True)
    # skip_checks=False: call_command omite los checks por omisión, y aquí importa el E002
    # (la llave maestra no es la que cifró los datos del respaldo).
    call_command("migrate", interactive=False, verbosity=0, skip_checks=False)
    # El ancla era de la instalación vacía; la del respaldo la escribe el primer evento de abajo.
    Path(settings.AUDITORIA_ANCLA).unlink(missing_ok=True)
    broken = broken_event()
    if broken is not None:
        raise RestoreError(
            _("La bitácora del respaldo fue alterada a partir del evento %(id)s.") % {"id": broken}
        )
    record("respaldo.restaurar", organization_id=_org_id(), data={"version": info.get("version")})
