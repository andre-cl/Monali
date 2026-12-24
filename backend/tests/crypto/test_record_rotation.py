"""Pendiente heredado de la fase 2: rotar llaves de expediente al quitar a alguien o pasar a E2E."""

import uuid
from collections.abc import Callable

import pytest

from apps.accounts.models import User
from apps.crypto import envelope as env
from apps.crypto import keys, services
from apps.crypto.models import OrgKey, RecordKey, RecordKeyGrant, UserKeys
from apps.orgs.models import Membership, Organization, Role
from apps.orgs.scope import activate
from tests.conftest import make_bundle
from tests.crypto_helpers import server_record

pytestmark = pytest.mark.django_db


@pytest.fixture
def org(make_org: Callable[..., Organization]) -> Organization:
    return make_org(mode=Organization.Mode.MULTI)


def _keyed(org: Organization, make_member: Callable[..., User], role: str = Role.TERAPEUTA) -> User:
    user = make_member(org, role)
    services.register_user_keys(user, make_bundle()[0])
    services.grant_org_key(org, user)
    return user


def _latest(record: RecordKey) -> RecordKey:
    latest = services.latest_record_key(record.record_uid)
    assert latest is not None
    return latest


def test_standard_removal_rekeys_records_with_org_copy(
    org: Organization, make_member: Callable[..., User]
) -> None:
    _keyed(org, make_member, Role.ADMIN)
    stays, leaving = _keyed(org, make_member), _keyed(org, make_member)
    with activate(org.pk):
        shared = server_record(org, grant_to=[stays, leaving])
        private = server_record(org, grant_to=[stays, leaving], org_copy=False)
        untouched = server_record(org, grant_to=[stays], org_copy=False)
    Membership.unscoped.filter(user=leaving).delete()
    services.revoke_org_access(org, leaving)
    # Con copia de organización: el servidor crea la versión 2 al momento, sin quien se fue.
    assert _latest(shared).version == 2 and not _latest(shared).rotation_needed
    assert not RecordKeyGrant.unscoped.filter(record_key=_latest(shared), user=leaving).exists()
    assert RecordKeyGrant.unscoped.filter(record_key=_latest(shared), user=stays).exists()
    # Sin copia: el servidor no tiene la llave; queda pendiente para un cliente.
    assert _latest(private).version == 1 and _latest(private).rotation_needed
    assert not _latest(untouched).rotation_needed


def test_switch_to_e2e_marks_records_with_org_copy(
    org: Organization, make_member: Callable[..., User]
) -> None:
    admin = _keyed(org, make_member, Role.ADMIN)
    with activate(org.pk):
        shared = server_record(org, grant_to=[admin])
        private = server_record(org, grant_to=[admin], org_copy=False)
    old_org_key = services.org_key_for_server(org)
    new, key_id = keys.random_key(), services.new_org_key_id(org)
    rewraps = {}
    for record in RecordKey.unscoped.filter(org_env__isnull=False):
        context = keys.record_context(record.key_id)
        rewraps[record.pk] = env.encrypt(
            new, key_id, env.decrypt(old_org_key, bytes(record.org_env), context), context
        )
    public = bytes(UserKeys.objects.get(user=admin).public_key)
    services.switch_to_e2e(
        org, key_id=key_id, grants={admin.pk: env.seal(public, key_id, new)}, record_rewraps=rewraps
    )
    # El servidor tuvo la llave maestra: las llaves con copia de organización quedan expuestas.
    assert _latest(shared).rotation_needed
    assert not _latest(private).rotation_needed


def test_client_uploads_the_next_version_and_clears_the_flag(
    org: Organization, make_member: Callable[..., User]
) -> None:
    admin = _keyed(org, make_member, Role.ADMIN)
    with activate(org.pk):
        record = server_record(org, grant_to=[admin], org_copy=False)
        services.revoke_record(record, _keyed(org, make_member))  # nadie más tenía entrega
        assert _latest(record).version == 1  # sin copia: no lo rota el servidor
        RecordKey.unscoped.filter(pk=record.pk).update(rotation_needed=True)
        public = bytes(UserKeys.objects.get(user=admin).public_key)
        key_id = keys.record_key_id(record.record_uid, 2)
        grants = {admin.pk: env.seal(public, key_id, keys.random_key())}
        v3_key_id = keys.record_key_id(record.record_uid, 3)
        v3_grants = {admin.pk: env.seal(public, v3_key_id, keys.random_key())}
        with pytest.raises(services.InvalidKeyMaterialError, match="version"):  # salta una versión
            services.store_client_record_key(
                org, record_uid=record.record_uid, org_env=None, grants=v3_grants, version=3
            )
        new = services.store_client_record_key(
            org, record_uid=record.record_uid, org_env=None, grants=grants, version=2
        )
    assert _latest(record) == new and not new.rotation_needed


def test_client_grant_for_the_latest_version(org: Organization, make_member: Callable[..., User]) -> None:
    admin, other = _keyed(org, make_member, Role.ADMIN), _keyed(org, make_member)
    with activate(org.pk):
        record = server_record(org, grant_to=[admin], org_copy=False)
        public = bytes(UserKeys.objects.get(user=other).public_key)
        services.store_client_record_grant(
            record, other.pk, env.seal(public, record.key_id, keys.random_key())
        )
        assert RecordKeyGrant.unscoped.filter(record_key=record, user=other).exists()
        with pytest.raises(services.InvalidKeyMaterialError):
            services.store_client_record_grant(record, other.pk, env.seal(public, "rec:otro:1", b"k"))
        recep = _keyed(org, make_member, Role.RECEPCIONISTA)
        with pytest.raises(services.InvalidKeyMaterialError):
            services.store_client_record_grant(record, recep.pk, env.seal(public, record.key_id, b"k"))
    assert OrgKey.unscoped.exists()
    assert services.latest_record_key(uuid.uuid4()) is None
