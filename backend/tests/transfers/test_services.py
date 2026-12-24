import io
import json
import tarfile
from collections.abc import Callable, Iterator
from pathlib import Path
from unittest import mock

import pytest
from django.conf import settings
from django.db import connection
from django.test import override_settings

from apps.audit.models import AuditEvent
from apps.crypto.backup import decrypt_stream
from apps.crypto.envelope import CryptoError
from apps.orgs.models import Organization
from apps.transfers import services
from apps.transfers.destinations import Folder
from apps.transfers.models import BackupKey

FRASE = "frase-sintetica-de-prueba"  # nosec B105


@pytest.fixture
def folder(tmp_path: Path) -> Iterator[Path]:
    with override_settings(RESPALDO_DESTINO=f"file://{tmp_path}/destino"):
        yield tmp_path / "destino"


def test_passphrase_must_be_long(db: None) -> None:
    with pytest.raises(ValueError):
        services.set_passphrase("corta")
    assert services.current_key() is None
    services.set_passphrase(FRASE)
    services.set_passphrase(FRASE + "-nueva")
    assert services.current_key() == bytes(BackupKey.objects.last().key)  # type: ignore[union-attr]


def test_not_configured(db: None, folder: Path) -> None:
    with pytest.raises(services.NotConfiguredError):
        services.create_backup()  # sin frase
    services.set_passphrase(FRASE)
    with override_settings(RESPALDO_DESTINO=""), pytest.raises(services.NotConfiguredError):
        services.create_backup()


def _open(path: Path) -> tarfile.TarFile:
    plain = io.BytesIO()
    with path.open("rb") as src:
        decrypt_stream(src, plain, FRASE)
    plain.seek(0)
    return tarfile.open(fileobj=plain)


def test_backup_contains_database_attachments_and_manifest(
    db: None, folder: Path, make_org: Callable[..., Organization]
) -> None:
    org = make_org()
    services.set_passphrase(FRASE)
    Path(settings.ADJUNTOS_DIR, "ab").mkdir(exist_ok=True)
    Path(settings.ADJUNTOS_DIR, "ab", "anexo.bin").write_bytes(b"cifrado")
    name = services.create_backup(actor_id=7)
    with _open(folder / name) as tar:
        names = tar.getnames()
        manifest = json.load(tar.extractfile("manifiesto.json"))  # type: ignore[arg-type]
        assert tar.extractfile("adjuntos/ab/anexo.bin").read() == b"cifrado"  # type: ignore[union-attr]
    assert manifest["base"] in names
    assert manifest["motor"] == connection.vendor
    assert manifest["migraciones"]["transfers"] == "0003_importaciones"
    event = AuditEvent.objects.get(action="respaldo.crear")
    assert (event.actor_id, event.organization_id, event.data["nombre"]) == (7, org.pk, name)


def test_retention_keeps_the_newest(db: None, folder: Path) -> None:
    services.set_passphrase(FRASE)
    with override_settings(RESPALDO_CONSERVAR=2):
        names = [services.create_backup() for _ in range(3)]
    assert sorted(e.nombre for e in Folder(str(folder)).list()) == names[1:]


def test_failure_is_audited(db: None, folder: Path) -> None:
    services.set_passphrase(FRASE)
    with mock.patch.object(Folder, "put", side_effect=OSError("disco lleno")), pytest.raises(OSError):
        services.create_backup()
    assert AuditEvent.objects.get(action="respaldo.error").data == {"error": "OSError"}


def test_due(db: None, folder: Path) -> None:
    assert services.due() is False  # sin frase
    services.set_passphrase(FRASE)
    assert services.due() is True  # destino vacío
    services.create_backup()
    assert services.due() is False  # el último tiene menos de 23 h
    with override_settings(RESPALDO_DESTINO=""):
        assert services.due() is False


def test_restore_refuses_an_installation_in_use(db: None, make_org: Callable[..., Organization]) -> None:
    make_org()
    with pytest.raises(services.RestoreError):
        services.restore(Path("no-importa"), FRASE)


@pytest.mark.parametrize(
    "change",
    [
        {"formato": 99},
        {"motor": "oracle"},
        {"migraciones": {"accounts": "9999_del_futuro"}},
    ],
)
def test_manifest_from_another_engine_or_newer_version_is_rejected(
    db: None, change: dict[str, object]
) -> None:
    manifest = services.manifest() | change
    with pytest.raises(services.RestoreError):
        services.check_manifest(manifest)
    services.check_manifest(services.manifest())


def test_task_runs_the_backup(db: None, folder: Path) -> None:
    from apps.transfers.tasks import respaldar

    services.set_passphrase(FRASE)
    assert respaldar.call(3).endswith(".monali-respaldo")


@pytest.mark.parametrize(
    ("code", "says"),
    [("version_desconocida", "formato anterior"), ("firma", "llave maestra"), ("autenticacion", "frase")],
)
def test_restore_errors_say_why(code: str, says: str) -> None:
    assert says in services.crypto_message(CryptoError(code))
