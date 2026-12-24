"""Escritura y verificación de la bitácora encadenada.

Cada hash es un HMAC con una subllave de la llave maestra: quien solo tiene la base no puede
recalcular la cadena después de alterarla. El último evento se ancla además en un archivo fuera
de la base (AUDITORIA_ANCLA): borrar los eventos finales deja el ancla apuntando a la nada.
"""

import hmac
import json
import logging
import os
from ipaddress import ip_address
from pathlib import Path
from typing import Any

from django.conf import settings
from django.db import connection, models, transaction
from django.http import HttpRequest
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.crypto import keys

GENESIS = "0" * 64
AUDIT_KEY = "monali:audit:v1"
_PG_LOCK_ID = 7_202_611  # número arbitrario fijo para pg_advisory_xact_lock
log = logging.getLogger(__name__)


def canonical(event: Any) -> str:
    """El evento como texto estable; también lo usa la migración 0003 (con modelos históricos)."""
    payload = {
        "created_at": event.created_at.isoformat(),
        "actor_id": event.actor_id,
        "organization_id": event.organization_id,
        "action": event.action,
        "object_type": event.object_type,
        "object_id": event.object_id,
        "ip": event.ip,
        "data": event.data,
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def digest(event: Any) -> str:
    key = keys.subkey(settings.MASTER_KEY, AUDIT_KEY)
    return hmac.new(key, (event.prev_hash + canonical(event)).encode(), "sha256").hexdigest()


def _write_anchor(event_id: int, event_hash: str) -> None:
    """Después del commit. Si falla se avisa en el log, pero la petición ya pasó: no se rompe."""
    path = Path(settings.AUDITORIA_ANCLA)
    try:
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(f"{event_id} {event_hash}\n")
        os.replace(tmp, path)  # atómico: nunca queda un ancla a medias
    except OSError as error:
        log.warning("No se pudo escribir el ancla de la bitácora en %s: %s", path, error)


def _anchor() -> tuple[int, str] | None:
    try:
        text = Path(settings.AUDITORIA_ANCLA).read_text()
    except FileNotFoundError:
        return None  # instalación nueva, o nunca se pudo escribir (ya se avisó en el log)
    event_id, _sep, event_hash = text.strip().partition(" ")
    return (int(event_id), event_hash) if event_id.isdigit() else (0, "")


def trusted_proxy(ip: str) -> bool:
    try:
        addr = ip_address(ip)
    except ValueError:
        return False
    addr = getattr(addr, "ipv4_mapped", None) or addr  # ::ffff:172.30.80.2 es la misma IPv4
    return any(addr in network for network in settings.PROXIES_CONFIABLES)


def client_ip(request: HttpRequest) -> str | None:
    """IP del cliente. Lee X-Forwarded-For de derecha a izquierda solo mientras quien la
    entregó sea un proxy de confianza: lo de la izquierda lo pudo escribir el cliente."""
    ip = request.META.get("REMOTE_ADDR") or None
    hops = request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")
    while ip and trusted_proxy(ip) and hops:
        hop = hops.pop().strip()
        try:
            ip_address(hop)
        except ValueError:
            break  # entrada ilegible: nos quedamos con el último salto válido
        ip = hop
    return ip


def record(
    action: str,
    *,
    request: HttpRequest | None = None,
    actor_id: int | None = None,
    organization_id: int | None = None,
    obj: models.Model | None = None,
    data: dict[str, Any] | None = None,
) -> AuditEvent:
    """Agrega un evento. Con `request` toma usuario, organización activa e IP de la petición."""
    ip = None
    if request is not None:
        user = getattr(request, "user", None)
        if actor_id is None and user is not None and user.is_authenticated:
            actor_id = user.pk
        membership = getattr(request, "membership", None)
        if organization_id is None and membership is not None:
            organization_id = membership.organization_id
        ip = client_ip(request)
    event = AuditEvent(
        actor_id=actor_id,
        organization_id=organization_id,
        action=action,
        object_type=obj._meta.label if obj is not None else "",
        object_id=str(obj.pk) if obj is not None else "",
        ip=ip,
        data=data or {},
    )
    with transaction.atomic():
        # Un escritor a la vez, para que dos eventos no tomen el mismo "anterior".
        # SQLite ya lo garantiza con transacciones IMMEDIATE.
        if connection.vendor == "postgresql":  # pragma: no cover  # se cubre en la corrida con PostgreSQL
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(%s)", [_PG_LOCK_ID])
        last = AuditEvent.objects.order_by("-id").values_list("hash", flat=True).first()
        event.prev_hash = last or GENESIS
        event.created_at = timezone.now()
        event.hash = digest(event)
        event.save()
        # Con varios workers un ancla puede quedar uno o dos eventos atrás: sigue siendo válida.
        transaction.on_commit(lambda: _write_anchor(event.pk, event.hash))
    return event


def broken_event() -> int | None:
    """Recorre la cadena; devuelve el id del primer evento alterado o None si está íntegra.

    Con ancla, el evento anclado debe seguir ahí con el mismo hash (si no, se truncó: devuelve
    su id; 0 si el ancla misma es ilegible)."""
    prev = GENESIS
    for event in AuditEvent.objects.order_by("id").iterator():
        if event.prev_hash != prev or digest(event) != event.hash:
            return event.pk
        prev = event.hash
    anchor = _anchor()
    if anchor is not None and not AuditEvent.objects.filter(pk=anchor[0], hash=anchor[1]).exists():
        return anchor[0]
    return None
