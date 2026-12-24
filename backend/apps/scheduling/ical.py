"""Feed iCal privado (RFC 5545) para suscribirse desde Google Calendar, Apple u Outlook.

Lo que va aquí termina en servidores de terceros: del paciente solo salen sus iniciales
(decisión de la fase 5). El token vive solo como hash en Membership.ical_token_hash.
"""

from datetime import UTC, datetime, timedelta

from django.utils import timezone
from django.utils.translation import gettext as _
from icalendar import Calendar, Event

from apps.orgs.models import Membership
from apps.patients.services import get_data
from apps.scheduling.models import Appointment

PAST, FUTURE = timedelta(days=30), timedelta(days=365)
_STATUS = {
    Appointment.Status.SOLICITADA: "TENTATIVE",
    Appointment.Status.CANCELADA: "CANCELLED",
}


def initials(patient_data: dict[str, str]) -> str:
    words = [patient_data.get("nombres", ""), patient_data.get("apellidos", "")]
    return " ".join(f"{w.strip()[0].upper()}." for w in words if w.strip())


def build(member: Membership, host: str) -> bytes:
    now = timezone.now()
    appts = (
        Appointment.unscoped.filter(
            organization_id=member.organization_id,
            therapist_id=member.user_id,
            patient__blocked_at__isnull=True,
            start__gte=now - PAST,
            start__lte=now + FUTURE,
        )
        .select_related("patient", "type", "room__location")
        .order_by("start")
    )
    cal = Calendar()
    cal.add("prodid", "-//Monali//Agenda//ES")
    cal.add("version", "2.0")
    cal.add("x-wr-calname", "Monali")
    stamp = datetime.now(UTC)
    for appt in appts:
        event = Event()
        event.add("uid", f"{appt.uid}@{host}")
        event.add("dtstamp", stamp)
        event.add("dtstart", appt.start.astimezone(UTC))
        event.add("dtend", appt.end.astimezone(UTC))
        summary = _("Cita · %(iniciales)s · %(tipo)s") % {
            "iniciales": initials(get_data(appt.patient)),
            "tipo": appt.type.name,
        }
        event.add("summary", summary)
        event.add("location", f"{appt.room.location.name} · {appt.room.name}" if appt.room else _("En línea"))
        event.add("status", _STATUS.get(appt.status, "CONFIRMED"))
        cal.add_component(event)
    return cal.to_ical()  # type: ignore[no-any-return]
