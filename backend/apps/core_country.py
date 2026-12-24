"""Interfaz de país. El núcleo solo conoce esto; lo específico vive en apps/country_xx.

Para agregar un país: crea apps/country_xx/pack.py con un objeto PACK que cumpla
CountryPack y agrega la app a INSTALLED_APPS. El país lo elige el asistente de primer arranque
(Organization.country); MONALI_PAIS solo es el valor por defecto.
"""

import random
from collections.abc import Callable, Mapping
from datetime import date
from functools import cache
from typing import Protocol

from django.apps import apps
from django.conf import settings
from django.utils.module_loading import import_string

# Recibe el texto capturado, lo devuelve normalizado o lanza ValueError con un mensaje claro.
Validator = Callable[[str], str]


class CountryPack(Protocol):
    code: str
    retention_years: int  # conservación mínima del expediente desde la última atención
    currency: str  # ISO 4217, para los precios de la agenda
    phone_prefix: str  # lada internacional sin «+», para WhatsApp y wa.me
    patient_fields: Mapping[str, Validator]  # campos de identificación propios del país
    professional_id: Validator  # cédula o licencia del profesionista (va en los PDF)
    # Datos que se quitan antes de la IA: entidad → expresión regular válida en Python y en
    # JavaScript (el navegador la usa en E2E). spec/deid-vectors.json guarda la copia de prueba.
    deid_patterns: Mapping[str, str]

    def fake_patient_fields(self, rng: random.Random) -> dict[str, str]:
        """Valores sintéticos y válidos de patient_fields, para monali_seed."""
        ...

    def holidays(self, year: int) -> set[date]:
        """Días festivos oficiales: cierran la agenda de quien no los trabaja."""
        ...


def installed_countries() -> list[str]:
    return sorted(
        c.label.removeprefix("country_") for c in apps.get_app_configs() if c.label.startswith("country_")
    )


@cache
def _pack(code: str) -> CountryPack:
    pack: CountryPack = import_string(f"apps.country_{code}.pack.PACK")
    return pack


def get_country_pack(code: str | None = None) -> CountryPack:
    """El paquete del país de la organización (una por instalación); sin ella, MONALI_PAIS.
    `code` lo fuerza: el asistente valida con el país elegido antes de crear la organización."""
    from apps.orgs.models import Organization  # el núcleo de países no depende de orgs al importar

    code = code or Organization.objects.values_list("country", flat=True).first()
    return _pack(code or settings.COUNTRY)
