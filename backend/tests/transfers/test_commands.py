from collections.abc import Callable, Iterator
from io import StringIO
from pathlib import Path

import pytest
from django.core.management import CommandError, call_command
from django.test import override_settings

from apps.orgs.models import Organization
from apps.transfers import services
from apps.transfers.destinations import Folder

FRASE = "frase-sintetica-de-prueba"  # nosec B105


@pytest.fixture
def folder(tmp_path: Path) -> Iterator[Path]:
    with override_settings(RESPALDO_DESTINO=f"file://{tmp_path}/destino"):
        yield tmp_path / "destino"


def _run(name: str, *args: str) -> str:
    out = StringIO()
    call_command(name, *args, stdout=out)
    return out.getvalue()


def test_backup_command(db: None, folder: Path) -> None:
    with pytest.raises(CommandError):
        _run("monali_respaldar")  # sin frase
    assert _run("monali_respaldar", "--si-toca") == ""  # sin frase: en silencio
    services.set_passphrase(FRASE)
    assert "monali-" in _run("monali_respaldar", "--si-toca")
    assert _run("monali_respaldar", "--si-toca") == ""  # ya hay uno reciente
    assert "monali-" in _run("monali_respaldar")
    assert len(Folder(str(folder)).list()) == 2
    [first, *_] = sorted(e.nombre for e in Folder(str(folder)).list())
    assert first in _run("monali_restaurar", "--listar")


def test_restore_command_errors(
    db: None, folder: Path, tmp_path: Path, make_org: Callable[..., Organization]
) -> None:
    assert _run("monali_restaurar", "--listar") == ""
    with pytest.raises(CommandError, match="Indica"):
        _run("monali_restaurar")
    frase = tmp_path / "frase"
    frase.write_text(FRASE + "\n")
    services.set_passphrase(FRASE)
    name = services.create_backup()
    (tmp_path / "mala").write_text("otra-frase-equivocada")
    with pytest.raises(CommandError, match="frase no es correcta"):
        _run("monali_restaurar", name, "--frase-archivo", str(tmp_path / "mala"))
    with pytest.raises(CommandError, match="nombre de respaldo no"):
        _run("monali_restaurar", "../no-existe", "--frase-archivo", str(frase))
    make_org()
    with pytest.raises(CommandError, match="ya tiene datos"):
        _run("monali_restaurar", name, "--frase-archivo", str(frase))
