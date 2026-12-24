import zipfile
from pathlib import Path

import pytest
from django.core.management import CommandError, call_command

from apps.country_mx.cie import CIE11_INCLUIDA, leer_tabulacion_oms, sincronizar_cie11
from apps.country_mx.models import CieCode

pytestmark = pytest.mark.django_db

ENCABEZADO = "Foundation URI\tLinearization URI\tCode\tBlockId\tTitleEN\tTitle\tClassKind\tChapterNo\n"
U = "http://id.who.int/icd/release/11/mms/"
# Mismas columnas que la tabulación de la OMS; filas inventadas.
FILAS = [
    f'e1\t{U}1\t\t\t"Mental disorders"\t"Trastornos mentales (sintético)"\tchapter\t06',
    f'e2\t{U}2\t\tBlockL1-6A0\t"- Block"\t"- Un bloque (sintético)"\tblock\t06',
    f'e3\t{U}3\t6B00\t\t"- - GAD"\t"- - Ansiedad sintética"\tcategory\t06',
    f'e4\t{U}4/unspecified\t6a7z\t\t"- - - Unspec"\t"- - - Depresión sintética"\tcategory\t06',
    f'e5\t{U}5\tXA0001\t\t"- Extension"\t"- Código de extensión (sintético)"\tcategory\tX',
    f'e6\t{U}6\tSK01\t\t"- TM2"\t""\tcategory\t26',
]


def _zip(tmp_path: Path, filas: list[str] = FILAS) -> Path:
    path = tmp_path / "SimpleTabulation-ICD-11-MMS-es.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("readme.txt", "no es la tabulación")
        z.writestr("SimpleTabulation-ICD-11-MMS-es.txt", "﻿" + ENCABEZADO + "\r\n".join(filas))
    return path


def test_reads_only_coded_spanish_diagnoses(tmp_path: Path) -> None:
    assert leer_tabulacion_oms(_zip(tmp_path)) == {
        "6B00": ("Ansiedad sintética", f"{U}3"),
        "6A7Z": ("Depresión sintética", f"{U}4/unspecified"),
    }


def test_rejects_a_file_that_is_not_the_who_tabulation(tmp_path: Path) -> None:
    other = tmp_path / "otro.zip"
    with zipfile.ZipFile(other, "w") as z:
        z.writestr("datos.csv", "clave,descripcion\n")
    with pytest.raises(ValueError):
        leer_tabulacion_oms(other)


def test_the_bundled_icd11_is_loaded_after_migrate() -> None:
    gad = CieCode.objects.get(version="cie11", code="6B00")
    assert gad.description == "Trastorno de ansiedad generalizada"
    assert gad.uri.startswith("http://id.who.int/icd/release/11/mms/")
    assert not CieCode.objects.filter(version="cie11", code__startswith="X").exists()
    assert CIE11_INCLUIDA.exists()


def test_sync_is_idempotent_and_keeps_imported_codes(tmp_path: Path) -> None:
    CieCode.objects.filter(version="cie11").delete()
    CieCode.objects.create(version="cie11", code="6B00", description="vieja", uri="u")
    CieCode.objects.create(version="cie11", code="ZZ99", description="importada", uri="u")
    sincronizar_cie11(archivo=_zip(tmp_path))
    sincronizar_cie11(archivo=_zip(tmp_path))
    rows = dict(CieCode.objects.filter(version="cie11").values_list("code", "description"))
    assert rows == {"6B00": "Ansiedad sintética", "6A7Z": "Depresión sintética", "ZZ99": "importada"}


def test_import_who_format_replaces_the_version(tmp_path: Path) -> None:
    call_command("monali_importar_cie", str(_zip(tmp_path)), "--edicion", "cie11", "--formato", "oms")
    assert set(CieCode.objects.filter(version="cie11").values_list("code", "uri")) == {
        ("6B00", f"{U}3"),
        ("6A7Z", f"{U}4/unspecified"),
    }


def test_icd11_csv_must_carry_the_uri(tmp_path: Path) -> None:
    before = CieCode.objects.filter(version="cie11").count()
    sin_uri = tmp_path / "sin.csv"
    sin_uri.write_text("clave,descripcion\n6B00,Ansiedad\n")
    with pytest.raises(CommandError, match="uri"):
        call_command("monali_importar_cie", str(sin_uri), "--edicion", "cie11")
    vacia = tmp_path / "vacia.csv"
    vacia.write_text("clave,descripcion,uri\n6B00,Ansiedad,\n")
    with pytest.raises(CommandError, match="No se importó nada"):
        call_command("monali_importar_cie", str(vacia), "--edicion", "cie11")
    assert CieCode.objects.filter(version="cie11").count() == before
    buena = tmp_path / "buena.csv"
    buena.write_text(f"clave,descripcion,uri\n6B00,Ansiedad,{U}3\n")
    call_command("monali_importar_cie", str(buena), "--edicion", "cie11")
    assert list(CieCode.objects.filter(version="cie11").values_list("code", "uri")) == [("6B00", f"{U}3")]


def test_who_format_needs_a_readable_zip(tmp_path: Path) -> None:
    with pytest.raises(CommandError):
        call_command("monali_importar_cie", str(tmp_path / "x.zip"), "--edicion", "cie11", "--formato", "oms")
