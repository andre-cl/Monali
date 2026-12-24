"""Desidentificación antes de la IA (fase 13b): mismos vectores que el navegador."""

import json
from pathlib import Path
from typing import Any

import pytest

from apps.ai import deid
from apps.country_mx.pack import PACK

VECTORS: dict[str, Any] = json.loads(
    (Path(__file__).resolve().parents[3] / "spec" / "deid-vectors.json").read_text()
)


def test_patterns_match_the_browser_copy() -> None:
    # El navegador recibe estos mismos patrones; si cambias uno, actualiza spec/deid-vectors.json.
    assert dict(PACK.deid_patterns) == VECTORS["patrones"]["mx"]
    assert VECTORS["correo"] == deid.CORREO


@pytest.mark.parametrize("case", VECTORS["casos"], ids=lambda c: c["texto"][:30])
def test_rules_vectors(case: dict[str, Any]) -> None:
    spans = deid.rule_spans(case["texto"], PACK.deid_patterns, case["nombres"])
    masked, mapping = deid.mask(case["texto"], spans)
    assert masked == case["esperado"]
    for label, value in mapping.items():
        masked = masked.replace(label, value)
    assert masked == case["texto"]


@pytest.mark.django_db
def test_ner_catches_unknown_names_and_places() -> None:
    masked, mapping = deid.deidentify("Su hermano Rodrigo Salinas vive en Monterrey.", [])
    assert "Rodrigo" not in masked and "Monterrey" not in masked
    assert set(mapping.values()) >= {"Rodrigo Salinas", "Monterrey"}


def test_available_needs_presidio_and_model(monkeypatch: pytest.MonkeyPatch) -> None:
    assert deid.available()
    monkeypatch.setattr(deid, "find_spec", lambda name: None)
    assert not deid.available()
