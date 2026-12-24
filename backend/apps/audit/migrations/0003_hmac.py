"""La cadena pasa de SHA-256 a HMAC con una subllave de la llave maestra (revisión fases 1-3,
MEDIA-1). Primero comprueba la cadena vieja: una cadena alterada no se "lava" con hashes nuevos.

Para reescribir los hashes quita los triggers de solo inserción y los vuelve a poner al final.
"""

import hashlib
import hmac
from collections.abc import Callable
from typing import Any

from django.conf import settings
from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.audit.services import AUDIT_KEY, GENESIS, canonical
from apps.audit.triggers import create_sql, drop_sql
from apps.crypto import keys


def _sha256(event: Any) -> str:
    return hashlib.sha256((event.prev_hash + canonical(event)).encode()).hexdigest()


def _hmac(event: Any) -> str:
    key = keys.subkey(settings.MASTER_KEY, AUDIT_KEY)
    return hmac.new(key, (event.prev_hash + canonical(event)).encode(), "sha256").hexdigest()


def _rehash(old: Callable[[Any], str], new: Callable[[Any], str]) -> Callable[..., None]:
    def run(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
        vendor = schema_editor.connection.vendor
        event_model = apps.get_model("audit", "AuditEvent")
        for statement in drop_sql(vendor):
            schema_editor.execute(statement)
        prev_old, prev_new = GENESIS, GENESIS
        for event in event_model.objects.order_by("id").iterator():
            if event.prev_hash != prev_old or old(event) != event.hash:
                raise RuntimeError(f"La bitácora fue alterada en el evento {event.pk}; no se migra.")
            prev_old = event.hash
            event.prev_hash = prev_new
            prev_new = new(event)
            event_model.objects.filter(pk=event.pk).update(prev_hash=event.prev_hash, hash=prev_new)
        for statement in create_sql(vendor):
            schema_editor.execute(statement)

    return run


class Migration(migrations.Migration):
    dependencies = [("audit", "0002_triggers")]
    operations = [migrations.RunPython(_rehash(_sha256, _hmac), _rehash(_hmac, _sha256))]
