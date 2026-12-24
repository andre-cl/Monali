"""Pruebas psicológicas en YAML: licencia, cortes sin huecos, tipos de reactivo y errores con su línea."""

import json
from pathlib import Path

import pytest
from django.conf import settings

from apps.templates_engine.validation import ASSESSMENT, TemplateError, parse_template

OK = """\
clave: ejemplo
nombre: {es: Ejemplo, en: Example}
licencia:
  tipo: dominio_publico
  fuente: Datos sintéticos de Monali
  version_es: Traducción propia
  url: https://example.org
opciones:
  - {valor: 0, etiqueta: Nunca}
  - {valor: 1, etiqueta: A veces}
  - {valor: 2, etiqueta: Siempre}
reactivos:
  - {id: r1, texto: Uno}
  - {id: r2, texto: Dos, invertido: true}
  - id: r3
    texto: Tres
    opciones:
      - {valor: 0, etiqueta: Nada}
      - {valor: 4, etiqueta: Mucho}
escalas:
  - id: total
    nombre: Total
    cortes:
      - {desde: 0, hasta: 3, etiqueta: Bajo}
      - {desde: 4, hasta: 8, etiqueta: Alto}
  - id: parcial
    nombre: Parcial
    reactivos: [r1, r2]
alertas:
  - {reactivo: r3, al_menos: 4}
"""


def _replace(old: str, new: str) -> str:
    assert old in OK
    return OK.replace(old, new, 1)


CASES: list[tuple[str, int, str]] = [
    (_replace("tipo: dominio_publico", "tipo: no_comercial"), 4, "'no_comercial' no es válido"),
    (_replace("  version_es: Traducción propia\n", ""), 4, "falta 'version_es'"),
    (_replace("fuente: Datos sintéticos de Monali", "fuente: ''"), 5, "no puede estar vacío"),
    (_replace("{valor: 1, etiqueta: A veces}", "{valor: uno, etiqueta: A veces}"), 10, "número entero"),
    (_replace("{id: r2, texto: Dos, invertido: true}", "{id: r1, texto: Dos}"), 14, "'r1' está repetido"),
    (_replace("{valor: 2, etiqueta: Siempre}", "{valor: 1, etiqueta: Siempre}"), 11, "'1' está repetida"),
    (_replace("reactivos: [r1, r2]", "reactivos: [r1, r9]"), 28, "'r9' no es un reactivo"),
    (_replace("{desde: 4, hasta: 8", "{desde: 5, hasta: 8"), 25, "hueco o traslape"),
    (_replace("{desde: 4, hasta: 8", "{desde: 3, hasta: 8"), 25, "hueco o traslape"),
    (_replace("{desde: 0, hasta: 3", "{desde: 1, hasta: 3"), 24, "empezar en 0"),
    (_replace("{desde: 4, hasta: 8", "{desde: 4, hasta: 7"), 25, "terminar en 8"),
    (_replace("{desde: 0, hasta: 3", "{desde: 3, hasta: 2"), 24, "'desde' no puede ser mayor"),
    (
        _replace("- {reactivo: r3, al_menos: 4}", "- {reactivo: r7, al_menos: 4}"),
        30,
        "'r7' no es un reactivo",
    ),
    (_replace("al_menos: 4}", "al_menos: 5}"), 30, "nunca se activa"),
    (_replace("  - id: parcial", "  - id: total"), 26, "'total' está repetido"),
]


@pytest.mark.parametrize(("text", "line", "fragment"), CASES)
def test_invalid_assessment_reports_the_right_line(text: str, line: int, fragment: str) -> None:
    with pytest.raises(TemplateError) as caught:
        parse_template(text, ASSESSMENT)
    first = caught.value.errors[0]
    assert (first.line, fragment in first.message) == (line, True), caught.value.errors


def test_valid_assessment_round_trips() -> None:
    definition = parse_template(OK, ASSESSMENT)
    assert definition["licencia"]["tipo"] == "dominio_publico"
    assert [r["id"] for r in definition["reactivos"]] == ["r1", "r2", "r3"]


def test_a_note_template_is_not_an_assessment() -> None:
    note = (settings.REPO_DIR / "content" / "templates" / "soap.yaml").read_text()
    with pytest.raises(TemplateError, match="falta 'reactivos'"):
        parse_template(note, ASSESSMENT)


BUNDLED = sorted((settings.REPO_DIR / "content" / "assessments").glob("*.yaml"))
VECTORS = json.loads((settings.REPO_DIR / "spec" / "assessment-vectors.json").read_text())


def test_bundled_assessments_exist() -> None:
    assert {p.stem for p in BUNDLED} == {"phq9", "gad7", "pcl5"}


@pytest.mark.parametrize("path", BUNDLED, ids=lambda p: p.stem)
def test_bundled_assessment_is_valid_and_has_hand_checked_cases(path: Path) -> None:
    """Puerta de la fase 8: 5 casos por prueba y los dos lados de cada punto de corte.
    Los califica vitest (frontend/src/assessments/score.test.ts); aquí solo se revisa que estén."""
    definition = parse_template(path.read_text(), ASSESSMENT)
    assert definition["clave"] == path.stem
    cases = [c for c in VECTORS["casos"] if c["prueba"] == path.stem]
    assert len(cases) >= 5
    for scale in definition["escalas"]:
        scores = {c["esperado"]["escalas"][scale["id"]]["puntaje"] for c in cases}
        for cut in scale.get("cortes", []):
            assert {cut["desde"], cut["hasta"]} <= scores, (scale["id"], cut)


def test_vectors_carry_the_current_definitions() -> None:
    """vitest no lee YAML: califica con las definiciones copiadas en los vectores. Si cambias una
    prueba en content/assessments/, copia aquí su definición nueva y revisa los casos."""
    for path in BUNDLED:
        assert VECTORS["definiciones"][path.stem] == parse_template(path.read_text(), ASSESSMENT), path.stem
    assert VECTORS["definiciones"]["ejemplo"] == parse_template(OK, ASSESSMENT)


# Fase 8d: preguntas de texto libre y de casillas, sin puntaje.
MIXED = """\
clave: entrevista
nombre: Entrevista
reactivos:
  - {id: animo, texto: '¿Cómo te sientes?', opciones: [{valor: 0, etiqueta: Mal}, {valor: 2, etiqueta: Bien}]}
  - {id: motivo, texto: Motivo de consulta, tipo: texto}
  - id: apoyo
    texto: ¿Con quién cuentas?
    tipo: casillas
    opciones:
      - {valor: 1, etiqueta: Familia}
      - {valor: 2, etiqueta: Amistades}
escalas:
  - id: total
    nombre: Total
    cortes:
      - {desde: 0, hasta: 1, etiqueta: Bajo}
      - {desde: 2, hasta: 2, etiqueta: Alto}
"""


def test_an_assessment_without_license_or_global_options_is_valid() -> None:
    """La licencia la exige la carga de las incluidas, no el esquema: una prueba propia no la lleva.
    Una escala sin lista de reactivos suma solo los de opción (los de texto y casillas no puntúan)."""
    definition = parse_template(MIXED, ASSESSMENT)
    assert [r.get("tipo", "opcion") for r in definition["reactivos"]] == ["opcion", "texto", "casillas"]


def test_an_assessment_may_have_no_scales() -> None:
    text = MIXED[: MIXED.index("escalas:")]
    assert "escalas" not in parse_template(text, ASSESSMENT)


def _mixed(old: str, new: str) -> str:
    assert old in MIXED
    return MIXED.replace(old, new, 1)


SCALE = "  - id: total\n    nombre: Total\n"
CHECKBOX_OPTIONS = (
    "    opciones:\n      - {valor: 1, etiqueta: Familia}\n      - {valor: 2, etiqueta: Amistades}\n"
)
MIXED_CASES: list[tuple[str, int, str]] = [
    (_mixed(SCALE, SCALE + "    reactivos: [motivo]\n"), 15, "'motivo' no se califica"),
    (MIXED + "alertas:\n  - {reactivo: apoyo, al_menos: 1}\n", 19, "'apoyo' no se califica"),
    (
        _mixed(", opciones: [{valor: 0, etiqueta: Mal}, {valor: 2, etiqueta: Bien}]}", "}"),
        4,
        "necesita opciones",
    ),
    (_mixed("    tipo: casillas\n" + CHECKBOX_OPTIONS, "    tipo: casillas\n"), 6, "necesita opciones"),
    (_mixed("tipo: texto", "tipo: escala"), 5, "'escala' no es válido"),
]


@pytest.mark.parametrize(("text", "line", "fragment"), MIXED_CASES)
def test_unscored_items_report_the_right_line(text: str, line: int, fragment: str) -> None:
    with pytest.raises(TemplateError) as caught:
        parse_template(text, ASSESSMENT)
    first = caught.value.errors[0]
    assert (first.line, fragment in first.message) == (line, True), caught.value.errors
