"""Puerta de la fase 13: 100 notas sintéticas con datos sembrados, detección ≥ 95 %.

El nombre del paciente llega como nombre conocido (así lo hará 13c); el tercero, la ciudad y la
calle solo los puede encontrar el NER. Un dato cuenta como escapado si sobrevive cualquiera de
sus palabras: «Juan [PERSONA_1]» todavía delata a Juan.
"""

import random
import re

import pytest
from faker import Faker

from apps.ai import deid
from apps.country_mx.synthetic import synthetic_curp

pytestmark = pytest.mark.django_db

PLANTILLAS = [
    "{paciente} acude puntual. Refiere conflicto con su jefe {tercero}. Teléfono {telefono}.",
    "Sesión con {pila}. Comenta que se mudó a {ciudad} y que su correo nuevo es {correo}.",
    "La paciente {paciente} (CURP {curp}) reporta insomnio desde que vive en {calle}.",
    "{pila} trae la constancia con RFC {rfc}. Habla de su madre, {tercero}, con enojo.",
    "Se acuerda llamar a {tercero} al {telefono} si {pila} no se presenta.",
    "Durante la sesión {pila} menciona un viaje a {ciudad} con {tercero}.",
    "Datos actualizados: {correo}, {telefono}, domicilio en {calle}, {ciudad}.",
    "{paciente} expresa culpa por la separación; {tercero} se quedó con los hijos.",
    "Facturar a nombre de {paciente}, RFC {rfc}, enviar a {correo}.",
    "Su pareja, {tercero}, la acompaña. {pila} llora al hablar de {ciudad}.",
]


def _notas(n: int) -> list[tuple[str, list[str], list[str]]]:
    fake, rng = Faker("es_MX"), random.Random(2026)
    fake.seed_instance(2026)
    notas = []
    for i in range(n):
        pila = fake.first_name()
        datos = {
            "pila": pila,
            "paciente": f"{pila} {fake.last_name()} {fake.last_name()}",
            "tercero": f"{fake.first_name()} {fake.last_name()}",
            "telefono": fake.phone_number(),
            "correo": fake.free_email(),
            "curp": synthetic_curp(rng),
            "rfc": fake.rfc(),
            "ciudad": fake.city(),
            "calle": fake.street_name(),
        }
        plantilla = PLANTILLAS[i % len(PLANTILLAS)]
        sembrados = [v for k, v in datos.items() if "{" + k + "}" in plantilla]
        notas.append((plantilla.format(**datos), [datos["paciente"]], sembrados))
    return notas


def _sobrevive(valor: str, texto: str) -> bool:
    palabras = [p for p in re.split(r"[\s,]+", valor) if len(p) >= 3 and p.lower() not in deid.PARTICULAS]
    return any(re.search(rf"(?<!\w){re.escape(p)}(?!\w)", texto, re.IGNORECASE) for p in palabras or [valor])


def test_deidentification_detects_at_least_95_percent_of_seeded_data() -> None:
    total, escapados = 0, []
    for texto, conocidos, sembrados in _notas(100):
        masked, _ = deid.deidentify(texto, conocidos)
        total += len(sembrados)
        escapados += [v for v in sembrados if _sobrevive(v, masked)]
    tasa = 1 - len(escapados) / total
    assert tasa >= 0.95, f"detección {tasa:.1%}; se escaparon: {escapados}"
