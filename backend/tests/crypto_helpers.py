"""Ayudantes de prueba que hacen "como cliente" lo que antes hacía el servidor.

En modo estándar la prueba toma la llave de organización del servidor, que es lo que tendría
el navegador de un administrador. El código de producción nunca genera llaves de expediente.
"""

import uuid
from collections.abc import Iterable
from typing import Any

from apps.crypto import envelope as env
from apps.crypto import keys, services
from apps.crypto.models import OrgKey, RecordKey, UserKeys
from apps.orgs.models import Organization


def server_record(org: Organization, *, grant_to: Iterable[Any] = (), org_copy: bool = True) -> RecordKey:
    """Llave de expediente nueva (versión 1) con copia de organización y/o entregas."""
    services.ensure_org_key(org)
    record_uid = uuid.uuid4()
    key_id = keys.record_key_id(record_uid, 1)
    record_key = keys.random_key()
    org_env = None
    if org_copy:
        current = OrgKey.unscoped.get(organization=org)
        org_env = env.encrypt(
            services.org_key_for_server(org), current.key_id, record_key, keys.record_context(key_id)
        )
    users = list(grant_to)
    public = {uk.user_id: bytes(uk.public_key) for uk in UserKeys.objects.filter(user__in=users)}
    if len(public) != len(users):
        raise services.InvalidKeyMaterialError("rol")
    grants = {user_id: env.seal(pk, key_id, record_key) for user_id, pk in public.items()}
    return services.store_client_record_key(org, record_uid=record_uid, org_env=org_env, grants=grants)


def grant_via_org_copy(record: RecordKey, user: Any) -> None:
    """Un administrador entrega la llave a `user` abriendo la copia de organización."""
    if record.org_env is None:
        raise env.CryptoError("sin_copia")
    org_key = services.org_key_for_server(record.organization)
    record_key = env.decrypt(org_key, bytes(record.org_env), keys.record_context(record.key_id))
    public = bytes(UserKeys.objects.get(user=user).public_key)
    services.store_client_record_grant(record, user.pk, env.seal(public, record.key_id, record_key))
