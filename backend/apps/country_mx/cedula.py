"""Cédula profesional (SEP): 7 u 8 dígitos. Solo se revisa la forma, no se consulta el registro."""

import re

from django.utils.translation import gettext as _

_CEDULA = re.compile(r"\d{7,8}")


def validate_cedula(raw: str) -> str:
    value = raw.strip()
    if not _CEDULA.fullmatch(value):
        raise ValueError(_("La cédula profesional tiene 7 u 8 dígitos."))
    return value
