from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from django.http import HttpRequest
from ninja import Router, Schema

from apps.audit.models import AuditEvent
from apps.orgs.permissions import requires

router = Router(tags=["bitácora"])


class EventOut(Schema):
    id: int
    created_at: datetime
    actor_id: int | None
    action: str
    object_type: str
    object_id: str
    ip: str | None
    data: dict[str, Any]


@router.get("", response=list[EventOut])
@requires("bitacora.ver")
def list_events(
    request: HttpRequest,
    limit: int = 50,
    offset: int = 0,
    actor: int | None = None,
    accion: str = "",
    desde: date | None = None,
    hasta: date | None = None,
) -> Any:
    """`accion` sin punto es un tipo («pacientes» → pacientes.*); con punto, una acción exacta.
    `desde` y `hasta` son días completos en la zona de la organización, ambos incluidos."""
    limit = max(1, min(limit, 200))
    org = request.membership.organization  # type: ignore[attr-defined]
    events = AuditEvent.objects.filter(organization_id=org.pk)
    if actor is not None:
        events = events.filter(actor_id=actor)
    if accion:
        exact = "." in accion
        events = events.filter(action=accion) if exact else events.filter(action__startswith=f"{accion}.")
    tz = ZoneInfo(org.time_zone)
    if desde is not None:
        events = events.filter(created_at__gte=datetime.combine(desde, time.min, tz))
    if hasta is not None:
        events = events.filter(created_at__lt=datetime.combine(hasta + timedelta(days=1), time.min, tz))
    return events.order_by("-id")[max(offset, 0) : max(offset, 0) + limit]
