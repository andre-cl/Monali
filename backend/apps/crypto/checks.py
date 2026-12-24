"""Al arrancar (migrate corre los checks de base de datos): la llave maestra debe ser la que
cifró los datos. Si /data/master_key se perdió y el entrypoint generó otra, mejor no arrancar
que seguir con secretos TOTP y llaves de organización que ya nadie puede abrir."""

from typing import Any

from django.core import checks
from django.db import DatabaseError

from apps.crypto import envelope as env
from apps.crypto.master import server_key_id
from apps.crypto.models import OrgKey


@checks.register(checks.Tags.database)
def master_key_matches_data(app_configs: Any, **kwargs: Any) -> list[checks.CheckMessage]:
    # Django solo pasa `databases` cuando debe tocar la base (migrate, check --database).
    if not kwargs.get("databases"):
        return []
    from apps.accounts.models import TOTPDevice

    try:
        stored = [
            *OrgKey.unscoped.exclude(server_env=None).values_list("server_env", flat=True)[:1],
            *TOTPDevice.objects.values_list("key_env", flat=True)[:1],
        ]
    except DatabaseError:  # antes de la primera migración aún no hay tablas
        return []
    found = {env.key_id(bytes(data)) for data in stored}
    expected = server_key_id()
    if found - {expected}:
        return [
            checks.Error(
                f"La llave maestra del servidor ({expected}) no es la que cifró los datos "
                f"({', '.join(sorted(found - {expected}))}). ¿Se perdió o se regeneró "
                "MONALI_MASTER_KEY_FILE? Restaura la original desde tu respaldo; no generes otra.",
                id="monali.E002",
            )
        ]
    return []
