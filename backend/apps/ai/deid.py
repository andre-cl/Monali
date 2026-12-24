"""Quita datos identificables antes de enviar texto a la IA (fase 13b).

Dos capas: reglas (patrones del país, correo y nombres conocidos: paciente, contactos), que
frontend/src/ai/desidentificar.ts repite igual para el modo E2E, y el NER de Presidio + spaCy
(nombres y lugares que nadie anotó), solo en el servidor. Cada valor se cambia por una etiqueta
[TIPO_n]; el mapa para revertirlo vuelve al navegador y nunca se guarda.
"""

import re
import unicodedata
from collections.abc import Iterable, Mapping
from functools import cache
from importlib.util import find_spec
from typing import Any, NamedTuple

from apps.core_country import get_country_pack

SPACY_MODEL = "es_core_news_lg"
CORREO = r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"
# Partículas de apellidos compuestos: solas no identifican a nadie.
PARTICULAS = frozenset({"del", "las", "los"})
_VARIANTES = {"a": "aáàäâ", "e": "eéèëê", "i": "iíìïî", "o": "oóòöô", "u": "uúùüû", "n": "nñ"}
_NER = {"PERSON": "PERSONA", "LOCATION": "LUGAR"}


class Span(NamedTuple):
    start: int
    end: int
    kind: str


def available() -> bool:
    return find_spec("presidio_analyzer") is not None and find_spec(SPACY_MODEL) is not None


def _name_regex(name: str) -> str:
    """Sin distinguir acentos: «Maria» encuentra «María» (y al revés)."""
    base = unicodedata.normalize("NFD", name.lower())
    base = "".join(c for c in base if not unicodedata.combining(c))
    return "".join(f"[{_VARIANTES[c]}]" if c in _VARIANTES else re.escape(c) for c in base)


def _name_terms(names: Iterable[str]) -> list[str]:
    """El nombre completo y cada parte de 3 letras o más: las notas suelen decir solo «María»."""
    terms: list[str] = []
    for name in names:
        words = name.split()
        terms += [" ".join(words), *(w for w in words if len(w) >= 3 and w.lower() not in PARTICULAS)]
    return [t for t in terms if t]


def rule_spans(text: str, patterns: Mapping[str, str], names: Iterable[str]) -> list[Span]:
    rules = [*patterns.items(), ("CORREO", CORREO)]
    rules += [("PERSONA", rf"(?<!\w){_name_regex(t)}(?!\w)") for t in _name_terms(names)]
    return [
        Span(m.start(), m.end(), kind)
        for kind, rx in rules
        for m in re.finditer(rx, text, re.IGNORECASE)
        if m.end() > m.start()
    ]


def mask(text: str, spans: Iterable[Span]) -> tuple[str, dict[str, str]]:
    """Traslapes: gana el que empieza antes y, si empatan, el más largo. Mismo valor, misma etiqueta."""
    out: list[str] = []
    labels: dict[tuple[str, str], str] = {}
    counts: dict[str, int] = {}
    pos = 0
    for s in sorted(spans, key=lambda s: (s.start, -s.end)):
        if s.start < pos:
            continue
        value = text[s.start : s.end]
        if (s.kind, value) not in labels:
            counts[s.kind] = counts.get(s.kind, 0) + 1
            labels[s.kind, value] = f"[{s.kind}_{counts[s.kind]}]"
        out += [text[pos : s.start], labels[s.kind, value]]
        pos = s.end
    out.append(text[pos:])
    return "".join(out), {label: value for (_, value), label in labels.items()}


@cache
def _analyzer() -> Any:
    # Solo el reconocedor de spaCy: los predefinidos de Presidio son para inglés y algunos usan
    # tldextract, que puede salir a internet (regla 7). Las reglas propias van en rule_spans.
    from presidio_analyzer import AnalyzerEngine, RecognizerRegistry
    from presidio_analyzer.nlp_engine import NlpEngineProvider
    from presidio_analyzer.predefined_recognizers import SpacyRecognizer

    nlp = NlpEngineProvider(
        nlp_configuration={
            "nlp_engine_name": "spacy",
            "models": [{"lang_code": "es", "model_name": SPACY_MODEL}],
        }
    ).create_engine()
    registry = RecognizerRegistry(supported_languages=["es"])
    registry.add_recognizer(SpacyRecognizer(supported_language="es", supported_entities=list(_NER)))
    return AnalyzerEngine(nlp_engine=nlp, registry=registry, supported_languages=["es"])


def deidentify(text: str, known_names: Iterable[str]) -> tuple[str, dict[str, str]]:
    spans = rule_spans(text, get_country_pack().deid_patterns, known_names)
    spans += [Span(r.start, r.end, _NER[r.entity_type]) for r in _analyzer().analyze(text, language="es")]
    return mask(text, spans)
