"""La CIE-11 en español que publica la OMS (CC BY-ND 3.0 IGO). Viene incluida tal como
la publica la OMS en content/cie/ y se carga en CieCode tras cada `migrate`."""

import csv
import io
import re
import zipfile
from pathlib import Path
from typing import Any

from django.conf import settings
from django.db import connection
from django.db.migrations.loader import MigrationLoader
from django.db.migrations.recorder import MigrationRecorder

from apps.country_mx.models import CieCode

CIE11_INCLUIDA = settings.REPO_DIR / "content" / "cie" / "SimpleTabulation-ICD-11-MMS-es-2026-01.zip"
NIVEL = re.compile(r"^(- )+")  # la OMS marca la profundidad con «- » al inicio del título


def leer_tabulacion_oms(archivo: Path) -> dict[str, tuple[str, str]]:
    """Clave → (título en español, URI). Solo categorías con clave y título en español, sin los
    códigos de extensión (capítulo X), que no son diagnósticos. ValueError si no es la tabulación."""
    try:
        with zipfile.ZipFile(archivo) as z:
            name = next(n for n in z.namelist() if n.startswith("SimpleTabulation") and n.endswith(".txt"))
            text = z.read(name).decode("utf-8-sig")
    except (OSError, zipfile.BadZipFile, StopIteration) as exc:
        raise ValueError(archivo) from exc
    codes = {}
    for row in csv.DictReader(io.StringIO(text, newline=""), delimiter="\t"):
        code, title = (row.get("Code") or "").strip().upper(), NIVEL.sub("", (row.get("Title") or "").strip())
        if code and title and row.get("ChapterNo") != "X":
            codes[code] = (title, (row.get("Linearization URI") or "").strip())
    if not codes:
        raise ValueError(archivo)
    return codes


def sincronizar_cie11(archivo: Path = CIE11_INCLUIDA, **_kwargs: Any) -> None:
    """Agrega o actualiza las claves incluidas sin borrar las que alguien importó."""
    leaves = MigrationLoader(connection).graph.leaf_nodes("country_mx")
    if not set(leaves) <= set(MigrationRecorder(connection).applied_migrations()):
        return  # migrate hacia atrás: la tabla aún no tiene la columna uri
    # shortcut: una clave que la OMS retire en otra versión no se borra; revisarlo al cambiar de versión.
    CieCode.objects.bulk_create(
        [
            CieCode(version=CieCode.Version.CIE11, code=code, description=title, uri=uri)
            for code, (title, uri) in leer_tabulacion_oms(archivo).items()
        ],
        batch_size=2000,
        update_conflicts=True,
        unique_fields=["version", "code"],
        update_fields=["description", "uri"],
    )
