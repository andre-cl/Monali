"""Interruptores de pruebas (fase 8b): listas de claves de prueba y de funciones apagadas."""

from django.utils.translation import gettext as _

from apps.orgs.models import Membership
from apps.orgs.permissions import DeniedError
from apps.templates_engine.models import Template

FUNCTIONS = {"remota", "consentimiento_remoto"}  # pruebas (8c) y consentimientos (9c) por link


def check_switches(org_id: int, keys: list[str]) -> list[str]:
    """Las claves sin repetir y en orden; 400 si alguna no es una prueba visible ni una función."""
    known = set(Template.visible_to(org_id, Template.Kind.PRUEBA).values_list("key", flat=True)) | FUNCTIONS
    unknown = sorted(set(keys) - known)
    if unknown:
        raise DeniedError(
            400, "interruptor", _("Clave desconocida: %(claves)s.") % {"claves": ", ".join(unknown)}
        )
    return sorted(set(keys))


def disabled_for(member: Membership) -> set[str]:
    """Lo apagado para esta persona: lo de la organización más lo suyo."""
    return set(member.organization.pruebas_desactivadas) | set(member.pruebas_desactivadas)
