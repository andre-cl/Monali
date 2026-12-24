"""Paquete de México."""

import random
from dataclasses import dataclass, field
from datetime import date
from types import MappingProxyType

from apps.core_country import Validator
from apps.country_mx.cedula import validate_cedula
from apps.country_mx.curp import validate_curp
from apps.country_mx.holidays import holidays
from apps.country_mx.synthetic import synthetic_curp


@dataclass(frozen=True)
class MexicoPack:
    code: str = "mx"
    # NOM-004-SSA3-2012: conservar el expediente al menos 5 años desde el último acto médico.
    retention_years: int = 5
    currency: str = "MXN"
    phone_prefix: str = "52"
    patient_fields: MappingProxyType[str, Validator] = field(
        default_factory=lambda: MappingProxyType({"curp": validate_curp})
    )

    professional_id: Validator = validate_cedula
    deid_patterns: MappingProxyType[str, str] = field(
        default_factory=lambda: MappingProxyType(
            {
                "CURP": r"\b[A-Z][AEIOUX][A-Z]{2}\d{6}[HMX][A-Z]{2}[B-DF-HJ-NP-TV-Z]{3}[0-9A-Z]\d\b",
                "RFC": r"\b[A-Z&]{3,4}\d{6}[A-Z\d]{3}\b",
                # 10 dígitos con lada de 2 o 3; prefijo (+52, +52 1, 01, 044, 045, 1) y extensión opcionales.
                "TELEFONO": (
                    r"(?<!\w)(?:(?:\+\d{1,3}\s?(?:\(\d\))?|52|0(?:44|45|1)?|1)[\s.-]?)?(?:\(?\d{2}\)?[\s.-]?\d{4}|\(?\d{3}\)?[\s.-]?\d{3})"
                    r"[\s.-]?\d{4}(?:\s?(?:x|ext\.?)\s?\d{1,5})?(?!\w)"
                ),
            }
        )
    )

    def fake_patient_fields(self, rng: random.Random) -> dict[str, str]:
        return {"curp": synthetic_curp(rng)}

    def holidays(self, year: int) -> set[date]:
        return holidays(year)


PACK = MexicoPack()
