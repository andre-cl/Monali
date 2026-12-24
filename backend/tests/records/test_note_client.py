"""Lo que valida el cliente antes de cifrar una nota (el servidor no ve el contenido)."""

from typing import Any

import pytest

from apps.records.client import check_note
from apps.templates_engine.validation import parse_template

DEFINITION = parse_template("""\
clave: t
nombre: T
campos:
  - {id: motivo, tipo: texto_enriquecido, etiqueta: Motivo, obligatorio: true}
  - {id: corto, tipo: texto_corto, etiqueta: Corto}
  - {id: riesgo, tipo: si_no, etiqueta: Riesgo, alerta: {igual: true}}
  - {id: animo, tipo: escala, etiqueta: Ánimo, min: 0, max: 10, alerta: {a_lo_mas: 2}}
  - {id: horas, tipo: numero, etiqueta: Horas, alerta: {al_menos: 12}}
  - {id: cuando, tipo: fecha, etiqueta: Cuándo}
  - id: modalidad
    tipo: seleccion
    etiqueta: Modalidad
    opciones: [{valor: presencial, etiqueta: P}, {valor: crisis, etiqueta: C}]
    alerta: {igual: crisis}
""")


@pytest.mark.parametrize(
    ("values", "alerts"),
    [
        ({"motivo": "x"}, []),
        ({"motivo": "x", "riesgo": True}, ["riesgo"]),
        ({"motivo": "x", "riesgo": False, "animo": 2}, ["animo"]),
        ({"motivo": "x", "animo": 3, "horas": 12.5}, ["horas"]),
        ({"motivo": "x", "modalidad": "crisis", "cuando": "2026-11-16", "corto": "y"}, ["modalidad"]),
        ({"motivo": "x", "animo": None, "corto": ""}, []),  # vacíos: sin valor, sin alerta
    ],
)
def test_alerts(values: dict[str, Any], alerts: list[str]) -> None:
    assert check_note(DEFINITION, values, complete=True) == alerts


@pytest.mark.parametrize(
    ("values", "problem"),
    [
        ({}, "motivo"),  # obligatorio
        ({"motivo": "  "}, "motivo"),
        ({"motivo": "x", "otro": 1}, "otro"),  # no existe en la plantilla
        ({"motivo": 3}, "motivo"),
        ({"motivo": "x", "riesgo": "sí"}, "riesgo"),
        ({"motivo": "x", "animo": 11}, "animo"),
        ({"motivo": "x", "animo": 2.5}, "animo"),
        ({"motivo": "x", "animo": True}, "animo"),
        ({"motivo": "x", "horas": "doce"}, "horas"),
        ({"motivo": "x", "cuando": "16/11/2026"}, "cuando"),
        ({"motivo": "x", "modalidad": "telefono"}, "modalidad"),
    ],
)
def test_invalid_values(values: dict[str, Any], problem: str) -> None:
    with pytest.raises(ValueError, match=problem):
        check_note(DEFINITION, values, complete=True)


def test_drafts_may_be_incomplete_but_not_wrong() -> None:
    assert check_note(DEFINITION, {}, complete=False) == []
    with pytest.raises(ValueError, match="animo"):
        check_note(DEFINITION, {"animo": 99}, complete=False)
