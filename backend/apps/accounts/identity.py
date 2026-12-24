"""Nombre y cédula profesional: salen en PDF y consentimientos firmados, así que se fijan una sola vez."""

from django.utils.translation import gettext as _

from apps.core_country import get_country_pack
from apps.orgs.permissions import DeniedError


def clean_identity(
    nombre: str, cedula: str, *, cedula_required: bool, country: str | None = None
) -> tuple[str, str]:
    """Valida lo que se escribe al registrarse.
    `country`: el elegido en el asistente, cuando la organización aún no existe."""
    name, cedula = nombre.strip()[:200], cedula.strip()
    if not name:
        raise DeniedError(400, "nombre", _("Escribe tu nombre."))
    if cedula_required and not cedula:
        raise DeniedError(400, "cedula", _("Escribe tu cédula profesional."))
    return name, clean_cedula(cedula, country) if cedula else ""


def clean_cedula(cedula: str, country: str | None = None) -> str:
    try:
        return get_country_pack(country).professional_id(cedula.strip())
    except ValueError as error:
        raise DeniedError(400, "cedula", str(error)) from error
