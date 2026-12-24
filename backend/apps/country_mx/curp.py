"""CURP: Clave Única de Registro de Población (RENAPO).

GODE 561231 H DF RRN 0 9
│    │      │ │  │   │ └ dígito verificador
│    │      │ │  │   └── homoclave: dígito si nació antes de 2000, letra desde 2000
│    │      │ │  └────── consonantes internas de apellidos y nombre
│    │      │ └───────── entidad de nacimiento (NE = nacido en el extranjero)
│    │      └─────────── sexo: H, M o X
│    └────────────────── fecha de nacimiento AAMMDD
└─────────────────────── letras de apellidos y nombre
"""

import re
from datetime import date

from django.utils.translation import gettext as _

# Claves de entidad de RENAPO; NE = nacido en el extranjero.
ENTIDADES = frozenset(
    (
        "AS", "BC", "BS", "CC", "CL", "CM", "CS", "CH", "DF", "DG", "GT", "GR", "HG", "JC", "MC", "MN", "MS",
        "NT", "NL", "OC", "PL", "QT", "QR", "SP", "SL", "SR", "TC", "TS", "TL", "VZ", "YN", "ZS", "NE",
    )
)  # fmt: skip
_PATRON = re.compile(r"^[A-Z][AEIOUX][A-Z]{2}\d{6}[HMX][A-Z]{2}[B-DF-HJ-NP-TV-Z]{3}[0-9A-Z]\d$")
_VALORES = "0123456789ABCDEFGHIJKLMNÑOPQRSTUVWXYZ"


def check_digit(first17: str) -> int:
    total = sum(_VALORES.index(c) * (18 - i) for i, c in enumerate(first17))
    return (10 - total % 10) % 10


def validate_curp(value: str) -> str:
    curp = value.strip().upper()
    if not _PATRON.match(curp) or curp[11:13] not in ENTIDADES:
        raise ValueError(_("La CURP no tiene el formato correcto."))
    century = 1900 if curp[16].isdigit() else 2000
    try:
        date(century + int(curp[4:6]), int(curp[6:8]), int(curp[8:10]))
    except ValueError as exc:
        raise ValueError(_("La fecha de nacimiento de la CURP no existe.")) from exc
    if check_digit(curp[:17]) != int(curp[17]):
        raise ValueError(_("El dígito verificador de la CURP no coincide."))
    return curp
