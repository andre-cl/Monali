"""Validación de plantillas YAML: cada error dice la línea correcta (puerta de la fase 4)."""

from pathlib import Path

import pytest
from django.conf import settings

from apps.templates_engine.validation import MAX_BYTES, TemplateError, parse_template

OK = """\
clave: prueba
nombre: {es: Prueba, en: Test}
campos:
  - id: motivo
    tipo: texto_enriquecido
    etiqueta: Motivo
    obligatorio: true
  - id: riesgo
    tipo: si_no
    etiqueta: Riesgo suicida
    alerta: {igual: true}
  - id: animo
    tipo: escala
    etiqueta: Ánimo
    min: 0
    max: 10
    alerta: {a_lo_mas: 2}
  - id: modalidad
    tipo: seleccion
    etiqueta: Modalidad
    opciones:
      - {valor: presencial, etiqueta: Presencial}
      - {valor: en_linea, etiqueta: En línea}
    alerta: {igual: en_linea}
"""


def _replace(old: str, new: str) -> str:
    assert old in OK
    return OK.replace(old, new, 1)


# (YAML, línea esperada del primer error, fragmento del mensaje)
CASES: list[tuple[str, int, str]] = [
    ("", 1, "vacía"),
    ("clave: x\nnombre: [sin cerrar\n", 3, "no se puede leer"),
    ("clave: x\n  nombre: mal sangrado\n", 2, "no se puede leer"),
    ("clave: &a x\nnombre: *a\ncampos: []\n", 1, "alias"),
    ("- una\n- lista\n", 1, "debe ser un objeto"),
    ("nombre: X\ncampos:\n  - {id: a, tipo: fecha, etiqueta: A}\n", 1, "falta 'clave'"),
    (_replace("clave: prueba\n", "clave: prueba\nclave: otra\n"), 2, "'clave' está repetida"),
    (_replace("clave: prueba", "clave: Prueba-1"), 1, "minúsculas"),
    (_replace("clave: prueba\n", "clave: prueba\nversion: 2\n"), 2, "'version' no es una propiedad válida"),
    (_replace("nombre: {es: Prueba, en: Test}", "nombre: {}"), 2, "no puede estar vacío"),
    (_replace("nombre: {es: Prueba, en: Test}", "nombre: {español: Prueba}"), 2, "'español'"),
    (_replace("nombre: {es: Prueba, en: Test}", "nombre: ''"), 2, "no puede estar vacío"),
    ("clave: x\nnombre: X\ncampos: []\n", 3, "al menos 1"),
    ("clave: x\nnombre: X\ncampos: hola\n", 3, "debe ser una lista"),
    (_replace("    tipo: texto_enriquecido\n", ""), 4, "falta 'tipo'"),
    (_replace("tipo: texto_enriquecido", "tipo: parrafo"), 5, "'parrafo' no es válido"),
    (_replace("    etiqueta: Motivo\n", ""), 4, "falta 'etiqueta'"),
    (_replace("obligatorio: true", "obligatorio: tal vez"), 7, "debe ser sí o no"),
    (_replace("    obligatorio: true\n", "    obligatorio: true\n    color: rojo\n"), 8, "'color'"),
    (_replace("  - id: riesgo", "  - id: motivo"), 8, "'motivo' está repetido"),
    (_replace("    obligatorio: true\n", "    alerta: {igual: true}\n"), 7, "'alerta' no aplica"),
    (_replace("alerta: {igual: true}", "alerta: {igual: 1}"), 11, "debe ser sí o no"),
    (_replace("alerta: {igual: true}", "alerta: {mayor: 1}"), 11, "falta 'igual'"),
    (_replace("    min: 0\n", ""), 12, "falta 'min'"),
    (_replace("min: 0", "min: cero"), 15, "debe ser un número entero"),
    (_replace("max: 10", "max: 0"), 16, "'min' debe ser menor que 'max'"),
    (_replace("alerta: {a_lo_mas: 2}", "alerta: {}"), 17, "no puede estar vacío"),
    (_replace("alerta: {a_lo_mas: 2}", "alerta: {a_lo_mas: dos}"), 17, "debe ser un número"),
    (_replace("    tipo: seleccion\n", "    tipo: seleccion\n    min: 1\n"), 20, "'min' no aplica"),
    (
        _replace(
            "      - {valor: en_linea, etiqueta: En línea}\n", "      - {valor: presencial, etiqueta: Otra}\n"
        ),
        23,
        "'presencial' está repetida",
    ),
    (
        _replace("      - {valor: presencial, etiqueta: Presencial}\n", "      - {valor: presencial}\n"),
        22,
        "falta 'etiqueta'",
    ),
    (
        _replace("alerta: {igual: en_linea}", "alerta: {igual: telefono}"),
        24,
        "'telefono' no es una de las opciones",
    ),
    (
        _replace(
            "    opciones:\n      - {valor: presencial, etiqueta: Presencial}\n"
            "      - {valor: en_linea, etiqueta: En línea}\n",
            "",
        ),
        18,
        "falta 'opciones'",
    ),
]


@pytest.mark.parametrize(("text", "line", "fragment"), CASES)
def test_invalid_template_reports_the_right_line(text: str, line: int, fragment: str) -> None:
    with pytest.raises(TemplateError) as caught:
        parse_template(text)
    first = caught.value.errors[0]
    assert (first.line, fragment in first.message) == (line, True), caught.value.errors
    assert str(caught.value).startswith(f"línea {line}: ")


def test_valid_template_round_trips() -> None:
    definition = parse_template(OK)
    assert definition["clave"] == "prueba"
    assert [c["id"] for c in definition["campos"]] == ["motivo", "riesgo", "animo", "modalidad"]
    assert definition["campos"][1]["alerta"] == {"igual": True}


def test_too_big_is_rejected_before_parsing() -> None:
    with pytest.raises(TemplateError, match="demasiado grande"):
        parse_template("#" * (MAX_BYTES + 1))


def test_several_errors_come_sorted_by_line() -> None:
    text = _replace("tipo: texto_enriquecido", "tipo: parrafo").replace("max: 10", "max: diez")
    with pytest.raises(TemplateError) as caught:
        parse_template(text)
    lines = [e.line for e in caught.value.errors]
    assert lines == sorted(lines) and len(lines) == 2


@pytest.mark.parametrize(
    "path", sorted((settings.REPO_DIR / "content" / "templates").glob("*.yaml")), ids=lambda p: p.stem
)
def test_bundled_templates_are_valid(path: Path) -> None:
    assert parse_template(path.read_text())["clave"] == path.stem
