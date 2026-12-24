"""Toda acción que el backend anota en la bitácora tiene nombre legible en cada idioma de la app.

Sin esto la pantalla de la bitácora cae en la clave cruda («agenda.solicitud_aprobar»)."""

import ast
import json
import re
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[3]
APPS = ROOT / "backend" / "apps"
LOCALES = ROOT / "frontend" / "src" / "i18n" / "locales"


def _actions() -> list[str]:
    """Primer argumento de cada `record(...)`; en un f-string cada `{…}` vale cualquier palabra."""
    found = set()
    for path in APPS.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if not (isinstance(node, ast.Call) and getattr(node.func, "id", None) == "record" and node.args):
                continue
            arg = node.args[0]
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                found.add(re.escape(arg.value))
            elif isinstance(arg, ast.JoinedStr):
                parts = arg.values
                found.add(
                    "".join(
                        re.escape(str(p.value)) if isinstance(p, ast.Constant) else "[a-z_]+" for p in parts
                    )
                )
    return sorted(found)


def _flat(tree: dict[str, Any], prefix: str = "") -> set[str]:
    keys: set[str] = set()
    for k, v in tree.items():
        keys |= _flat(v, f"{prefix}{k}.") if isinstance(v, dict) else {f"{prefix}{k}"}
    return keys


ACTIONS = _actions()


def test_finds_the_actions() -> None:
    assert "pacientes\\.ver" in ACTIONS
    assert "agenda\\.paciente_[a-z_]+" in ACTIONS


@pytest.mark.parametrize("locale", ["es-MX", "en"])
def test_every_action_has_a_name(locale: str) -> None:
    bitacora = json.loads((LOCALES / f"{locale}.json").read_text())["bitacora"]
    names = _flat(bitacora["acciones"])
    missing = [a for a in ACTIONS if not any(re.fullmatch(a, n) for n in names)]
    assert missing == []
    # El filtro «Tipo de acción» agrupa por la parte antes del punto.
    prefixes = {a.split("\\.")[0] for a in ACTIONS}
    assert sorted(prefixes - set(bitacora["categorias"])) == []
