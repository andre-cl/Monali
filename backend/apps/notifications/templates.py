"""Textos de los avisos automáticos. Cada evento tiene un asunto y un cuerpo
traducibles por defecto; el consultorio puede cambiarlos con variables."""

import re

from django.utils.translation import gettext as _

from apps.notifications.channels import Message
from apps.notifications.models import MessageTemplate
from apps.orgs.models import Organization

EVENTOS = (
    "solicitud_recibida",
    "aprobada",
    "rechazada",
    "recordatorio_24h",
    "cancelada",
    "reprogramada",
    "serie_cancelada",
    "tarea_asignada",
)


VARIABLES = ("consultorio", "fecha", "hora", "terapeuta", "direccion", "sala", "paciente")
# Regex y no str.format: "{x.__class__}" en una plantilla daría acceso a atributos de Python.
_VARIABLE = re.compile(r"\{([^{}]*)\}")


def variables_invalidas(texto: str) -> list[str]:
    return [m.group(0) for m in _VARIABLE.finditer(texto) if m.group(1) not in VARIABLES]


def _llenar(texto: str, valores: dict[str, str]) -> str:
    # Una variable desconocida queda tal cual; guardar_mensaje ya no las deja pasar.
    return _VARIABLE.sub(
        lambda m: valores.get(m.group(1), "") if m.group(1) in VARIABLES else m.group(0), texto
    )


def render(org: Organization, evento: str, datos: dict[str, str]) -> Message:
    """El texto del consultorio si lo hay (cada campo vacío cae al de por defecto)."""
    subject, text = por_defecto(evento, org.name)
    propio = MessageTemplate.unscoped.filter(organization=org, evento=evento).first()
    if propio is not None:
        valores = {**datos, "consultorio": org.name}
        subject = _llenar(propio.asunto, valores) if propio.asunto else subject
        text = _llenar(propio.cuerpo, valores) if propio.cuerpo else text
    return Message(text=text, subject=subject)


def por_defecto(evento: str, org_name: str) -> tuple[str, str]:
    textos = {
        "solicitud_recibida": (
            _("Recibimos tu solicitud de cita"),
            _("Hola. %(org)s recibió tu solicitud de cita. Te avisaremos cuando la revisen.")
            % {"org": org_name},
        ),
        "aprobada": (
            _("Tu cita está confirmada"),
            _("Hola. %(org)s confirmó tu cita.") % {"org": org_name},
        ),
        "rechazada": (
            _("Tu solicitud de cita no pudo agendarse"),
            _("Hola. %(org)s no pudo agendar tu solicitud. Puedes elegir otro horario.") % {"org": org_name},
        ),
        "recordatorio_24h": (
            _("Recordatorio de tu cita"),
            _("Hola. Te recordamos tu cita de mañana con %(org)s.") % {"org": org_name},
        ),
        "cancelada": (
            _("Tu cita fue cancelada"),
            _("Hola. %(org)s canceló tu cita.") % {"org": org_name},
        ),
        "serie_cancelada": (
            _("Tus próximas citas fueron canceladas"),
            _("Hola. %(org)s canceló tus próximas citas.") % {"org": org_name},
        ),
        # Genérico a propósito: el contenido de la tarea no sale del expediente.
        "tarea_asignada": (
            _("Tienes una tarea de tu consultorio"),
            _("Hola. %(org)s te dejó una tarea. Pregunta a tu consultorio los detalles.") % {"org": org_name},
        ),
        "reprogramada": (
            _("Tu cita cambió de horario"),
            _("Hola. %(org)s cambió el horario de tu cita.") % {"org": org_name},
        ),
    }
    return textos[evento]
