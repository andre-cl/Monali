"""Plantillas YAML (notas y pruebas): leer, validar contra spec/<esquema>.json y explicar cada error con
su número de línea ("línea 12: falta 'tipo'").

PyYAML compone primero el árbol de nodos (cada uno sabe su línea) y jsonschema dice la ruta
del error; con la ruta se busca el nodo y su línea.
"""

import json
import re
from dataclasses import dataclass
from functools import cache
from typing import Any

import yaml
from django.conf import settings
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from jsonschema import Draft202012Validator, ValidationError

MAX_BYTES = 64 * 1024
NOTE = "template-schema"
ASSESSMENT = "assessment-schema"
CONSENT = "consent-schema"
# Variables de un consentimiento: las llena el navegador (el nombre del paciente va cifrado).
CONSENT_VARIABLES = ("paciente", "profesionista", "cedula")

_JSON_TYPES = {
    "object": gettext_lazy("un objeto"),
    "array": gettext_lazy("una lista"),
    "string": gettext_lazy("texto"),
    "boolean": gettext_lazy("sí o no"),
    "integer": gettext_lazy("un número entero"),
    "number": gettext_lazy("un número"),
}


@dataclass(frozen=True)
class Problem:
    line: int
    message: str


class TemplateError(ValueError):
    def __init__(self, errors: list[Problem]) -> None:
        self.errors = sorted(errors, key=lambda e: e.line)  # estable: mismo renglón, orden del esquema
        super().__init__(
            "\n".join(
                _("línea %(linea)s: %(mensaje)s") % {"linea": e.line, "mensaje": e.message}
                for e in self.errors
            )
        )


@cache
def validator(schema: str = NOTE) -> Draft202012Validator:
    return Draft202012Validator(json.loads((settings.REPO_DIR / "spec" / f"{schema}.json").read_text()))


def parse_template(text: str, schema: str = NOTE) -> dict[str, Any]:
    """La definición de la plantilla (dict) o TemplateError con todos los problemas.
    `schema` es NOTE (plantillas de nota), ASSESSMENT (pruebas psicológicas) o CONSENT."""
    if len(text.encode()) > MAX_BYTES:
        raise TemplateError([Problem(1, _("la plantilla es demasiado grande (máximo 64 KB)"))])
    root = _compose(text)
    data = yaml.safe_load(text)
    problems, seen = [], set()
    for error in validator(schema).iter_errors(data):
        key, message = _explain(error)
        line = _line(root, list(error.absolute_path), key)
        if key is None or (line, key) not in seen:  # una clave sobrante falla dos reglas: un mensaje
            problems.append(Problem(line, message))
        seen.add((line, key))
    if not problems:
        semantic = {NOTE: _semantic, ASSESSMENT: _semantic_assessment, CONSENT: _semantic_consent}
        problems = semantic[schema](root, data)
    if problems:
        raise TemplateError(problems)
    return data  # type: ignore[no-any-return]  # el esquema exige un objeto


def _compose(text: str) -> yaml.Node:
    unreadable = _("el YAML no se puede leer (revisa la sangría, los dos puntos y las comillas)")
    try:
        # Sin anclas ni alias: evitan bombas de expansión y nadie los necesita en una plantilla.
        for token in yaml.scan(text, Loader=yaml.SafeLoader):
            if isinstance(token, (yaml.AnchorToken, yaml.AliasToken)):
                raise TemplateError(
                    [Problem(token.start_mark.line + 1, _("no se permiten anclas ni alias (& y *)"))]
                )
        root = yaml.compose(text, Loader=yaml.SafeLoader)
    except yaml.MarkedYAMLError as exc:
        mark = exc.problem_mark or exc.context_mark
        raise TemplateError([Problem(mark.line + 1 if mark else 1, unreadable)]) from exc
    if root is None:
        raise TemplateError([Problem(1, _("la plantilla está vacía"))])
    _check_duplicate_keys(root)
    return root


def _check_duplicate_keys(node: yaml.Node) -> None:
    if isinstance(node, yaml.MappingNode):
        seen: set[Any] = set()
        for key, value in node.value:
            if key.value in seen:
                raise TemplateError(
                    [Problem(key.start_mark.line + 1, _("'%(clave)s' está repetida") % {"clave": key.value})]
                )
            seen.add(key.value)
            _check_duplicate_keys(value)
    elif isinstance(node, yaml.SequenceNode):
        for item in node.value:
            _check_duplicate_keys(item)


def _node(root: yaml.Node, path: list[Any]) -> yaml.Node:
    node = root
    for step in path:
        if isinstance(node, yaml.MappingNode):
            node = next(v for k, v in node.value if k.value == step)
        else:
            node = node.value[step]
    return node


def _line(root: yaml.Node, path: list[Any], key: str | None = None) -> int:
    """Línea del nodo en `path`; con `key`, la de esa clave dentro del objeto."""
    node = _node(root, path)
    if key is not None and isinstance(node, yaml.MappingNode):
        node = next((k for k, _v in node.value if k.value == key), node)
    return node.start_mark.line + 1


def _name(path: list[Any]) -> str:
    keys = [p for p in path if isinstance(p, str)]
    return keys[-1] if keys else _("la plantilla")


def _explain(error: ValidationError) -> tuple[str | None, str]:
    """(clave a señalar dentro del objeto o None, mensaje)."""
    path = list(error.absolute_path)
    name, kind = _name(path), error.validator
    instance: Any = error.instance
    value: Any = error.validator_value
    schema: Any = error.schema
    if kind == "required":
        missing = next(p for p in value if p not in instance)
        return None, _("falta '%(campo)s'") % {"campo": missing}
    if kind == "additionalProperties":
        allowed = set(schema.get("properties", {}))
        patterns = list(schema.get("patternProperties", {}))
        extra = next(k for k in instance if k not in allowed and not any(re.search(p, k) for p in patterns))
        return extra, _("'%(campo)s' no es una propiedad válida") % {"campo": extra}
    if kind == "enum" and "propertyNames" in error.schema_path:
        return instance, _("'%(campo)s' no aplica a este tipo de campo") % {"campo": instance}
    if kind == "enum":
        options = ", ".join(value)
        return None, _("'%(valor)s' no es válido; usa uno de: %(opciones)s") % {
            "valor": instance,
            "opciones": options,
        }
    if kind == "type":
        expected = value if isinstance(value, str) else value[0]
        return None, _("'%(campo)s' debe ser %(tipo)s") % {"campo": name, "tipo": _JSON_TYPES[expected]}
    if kind in ("minLength", "minProperties"):
        return None, _("'%(campo)s' no puede estar vacío") % {"campo": name}
    if kind == "minItems":
        return None, _("'%(campo)s' necesita al menos 1 elemento") % {"campo": name}
    if kind == "pattern":
        return None, _("'%(valor)s' no es válido: usa minúsculas, números y _ (empieza con letra)") % {
            "valor": instance
        }
    # El esquema no usa otras reglas; si alguien agrega una, el mensaje sigue siendo útil.
    return None, _("'%(campo)s' no es válido") % {"campo": name}  # pragma: no cover


def _semantic(root: yaml.Node, data: dict[str, Any]) -> list[Problem]:
    """Reglas que JSON Schema no expresa bien: repetidos, rangos y alertas contra opciones."""
    problems: list[Problem] = []
    ids: set[str] = set()
    for i, field in enumerate(data["campos"]):
        at = ["campos", i]
        if field["id"] in ids:
            problems.append(
                Problem(_line(root, at, "id"), _("el id '%(id)s' está repetido") % {"id": field["id"]})
            )
        ids.add(field["id"])
        if "min" in field and "max" in field and field["min"] >= field["max"]:
            problems.append(Problem(_line(root, at, "max"), _("'min' debe ser menor que 'max'")))
        values: set[str] = set()
        for j, option in enumerate(field.get("opciones", [])):
            if option["valor"] in values:
                problems.append(
                    Problem(
                        _line(root, [*at, "opciones", j]),
                        _("la opción '%(valor)s' está repetida") % {"valor": option["valor"]},
                    )
                )
            values.add(option["valor"])
        alert = field.get("alerta", {}).get("igual")
        if field["tipo"] == "seleccion" and alert not in values and alert is not None:
            problems.append(
                Problem(
                    _line(root, at, "alerta"), _("'%(valor)s' no es una de las opciones") % {"valor": alert}
                )
            )
    return problems


def _repeated(
    root: yaml.Node, items: list[dict[str, Any]], at: list[Any], key: str, message: str
) -> list[Problem]:
    seen: set[Any] = set()
    problems = []
    for i, item in enumerate(items):
        if item[key] in seen:
            problems.append(Problem(_line(root, [*at, i], key), message % {"id": item[key]}))
        seen.add(item[key])
    return problems


def _semantic_assessment(root: yaml.Node, data: dict[str, Any]) -> list[Problem]:
    """Repetidos, referencias a reactivos y puntos de corte contiguos de mínimo a máximo.
    Solo los reactivos de opción (tipo por omisión) se califican; texto y casillas no."""
    repeated_option = _("la opción '%(id)s' está repetida")
    problems = _repeated(root, data.get("opciones", []), ["opciones"], "valor", repeated_option)
    problems += _repeated(root, data["reactivos"], ["reactivos"], "id", _("el id '%(id)s' está repetido"))
    problems += _repeated(root, data.get("escalas", []), ["escalas"], "id", _("el id '%(id)s' está repetido"))
    values: dict[str, list[int]] = {}  # solo los que se califican
    unscored: set[str] = set()
    for i, item in enumerate(data["reactivos"]):
        kind = item.get("tipo", "opcion")
        if "opciones" in item:
            at = ["reactivos", i, "opciones"]
            problems += _repeated(root, item["opciones"], at, "valor", repeated_option)
        if kind == "texto":
            unscored.add(item["id"])
            continue
        # Casillas: sus propias opciones, nunca las globales (esas son de la escala de respuesta).
        options = item.get("opciones", data.get("opciones") if kind == "opcion" else None)
        if not options:
            problems.append(Problem(_line(root, ["reactivos", i], "id"), _("el reactivo necesita opciones")))
            continue
        if kind == "casillas":
            unscored.add(item["id"])
        else:
            values[item["id"]] = [o["valor"] for o in options]
    unknown = _("'%(id)s' no es un reactivo de esta prueba")
    not_scored = _("'%(id)s' no se califica: solo los reactivos de opción entran en escalas y alertas")

    def wrong(item_id: str) -> str:
        return (not_scored if item_id in unscored else unknown) % {"id": item_id}

    for i, scale in enumerate(data.get("escalas", [])):
        at = ["escalas", i]
        ids = scale.get("reactivos", list(values))
        bad = [j for j, item_id in enumerate(ids) if item_id not in values]
        if bad:
            problems.append(Problem(_line(root, [*at, "reactivos", bad[0]]), wrong(ids[bad[0]])))
            continue
        if not ids:
            problems.append(Problem(_line(root, at, "id"), _("la escala no tiene reactivos que calificar")))
            continue
        low = sum(min(values[item_id]) for item_id in ids)
        high = sum(max(values[item_id]) for item_id in ids)
        problems += _cuts(root, [*at, "cortes"], scale.get("cortes", []), low, high)
    for i, alert in enumerate(data.get("alertas", [])):
        at = ["alertas", i]
        if alert["reactivo"] not in values:
            problems.append(Problem(_line(root, at, "reactivo"), wrong(alert["reactivo"])))
        elif alert["al_menos"] > max(values[alert["reactivo"]]):
            problems.append(
                Problem(
                    _line(root, at, "al_menos"),
                    _("la alerta nunca se activa: ningún valor llega a ese mínimo"),
                )
            )
    return problems


def _cuts(root: yaml.Node, at: list[Any], cuts: list[dict[str, Any]], low: int, high: int) -> list[Problem]:
    """Cada puntaje posible cae en exactamente un corte: el primero empieza en el mínimo, cada
    uno sigue al anterior sin hueco ni traslape y el último termina en el máximo."""
    expected = low
    for i, cut in enumerate(cuts):
        line = _line(root, [*at, i])
        if cut["desde"] > cut["hasta"]:
            return [Problem(line, _("'desde' no puede ser mayor que 'hasta'"))]
        if cut["desde"] != expected:
            message = (
                _("el primer corte debe empezar en %(n)s, el puntaje mínimo")
                if i == 0
                else _("hay un hueco o traslape: este corte debe empezar en %(n)s")
            )
            return [Problem(line, message % {"n": expected})]
        expected = cut["hasta"] + 1
    if cuts and expected != high + 1:
        return [
            Problem(
                _line(root, [*at, len(cuts) - 1]),
                _("el último corte debe terminar en %(n)s, el puntaje máximo") % {"n": high},
            )
        ]
    return []


def _semantic_consent(root: yaml.Node, data: dict[str, Any]) -> list[Problem]:
    """Solo variables conocidas: una mal escrita saldría tal cual en el texto que firma el paciente."""
    texts = data["texto"].values() if isinstance(data["texto"], dict) else [data["texto"]]
    unknown = sorted({v for t in texts for v in re.findall(r"{{\s*(\w+)\s*}}", t)} - set(CONSENT_VARIABLES))
    return [
        Problem(
            _line(root, [], "texto"),
            _("'%(variable)s' no es una variable; usa: %(opciones)s")
            % {"variable": v, "opciones": ", ".join(CONSENT_VARIABLES)},
        )
        for v in unknown
    ]
