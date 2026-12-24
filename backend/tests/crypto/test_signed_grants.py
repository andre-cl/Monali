"""Entregas firmadas (6c): el servidor firma las suyas en modo estándar, el cliente firma las
suyas, y en E2E una entrega sin firma de persona no vale."""

import uuid
from collections.abc import Callable

import pytest

from apps.accounts.models import User
from apps.crypto import envelope as env
from apps.crypto import keys, services, signing
from apps.crypto.models import OrgKeyGrant, RecordKeyGrant, UserKeys
from apps.orgs.models import Organization, Role
from apps.orgs.scope import activate
from tests.conftest import PASSWORD

pytestmark = pytest.mark.django_db


def _member(
    org: Organization, make_member: Callable[..., User], role: str = Role.TERAPEUTA
) -> tuple[User, bytes]:
    user = make_member(org, role)
    bundle, _ = keys.build_user_bundle(PASSWORD, 1, 8192)
    services.register_user_keys(user, bundle)
    master = keys.derive_master(PASSWORD, keys.b64d(bundle["kdf"]["salt"]), 1, 8192)
    private: bytes = env.decrypt(
        keys.subkey(master, keys.WRAP), keys.b64d(bundle["privada"]), keys.PRIVATE_KEY_CONTEXT
    )
    return user, private


def _valid(grant: OrgKeyGrant | RecordKeyGrant, key_id: str) -> bool:
    """Lo que hará el navegador antes de usar una llave."""
    message = signing.grant_message(key_id, grant.user_id, bytes(grant.env))
    if grant.signed_by_id is None:
        return signing.verify(signing.server_sign_public(), message, bytes(grant.signature))
    sign_public = bytes(UserKeys.objects.get(user_id=grant.signed_by_id).sign_public_key)
    return signing.verify(sign_public, message, bytes(grant.signature))


def test_standard_mode_server_signs_its_grants(
    make_org: Callable[..., Organization], make_member: Callable[..., User]
) -> None:
    org = make_org()
    user, _private = _member(org, make_member)
    services.grant_org_key(org, user)
    grant = OrgKeyGrant.unscoped.select_related("org_key").get(user=user)
    assert grant.signed_by_id is None and _valid(grant, grant.org_key.key_id)
    # Quien solo tiene la base no puede fabricar una entrega: la firma no cuadra con otro sobre.
    tampered = bytes(grant.env)[:-1] + bytes([bytes(grant.env)[-1] ^ 0xFF])  # siempre distinto
    OrgKeyGrant.unscoped.filter(pk=grant.pk).update(env=tampered)
    assert not _valid(OrgKeyGrant.unscoped.get(pk=grant.pk), grant.org_key.key_id)


def test_client_signature_is_verified_and_recorded(
    make_org: Callable[..., Organization], make_member: Callable[..., User]
) -> None:
    org = make_org(mode=Organization.Mode.MULTI)
    owner, owner_private = _member(org, make_member)
    other, _ = _member(org, make_member)
    services.ensure_org_key(org)
    record_uid = uuid.uuid4()
    key_id = keys.record_key_id(record_uid, 1)
    record_key = keys.random_key()
    pub = bytes(UserKeys.objects.get(user=owner).public_key)
    sealed = env.seal(pub, key_id, record_key)
    signature = signing.sign(owner_private, signing.grant_message(key_id, owner.pk, sealed))
    with activate(org.pk):
        with pytest.raises(services.InvalidKeyMaterialError, match="firma"):  # firma de otro mensaje
            services.store_client_record_key(
                org,
                record_uid=record_uid,
                org_env=None,
                grants={owner.pk: sealed},
                signatures={owner.pk: signature[:-1] + bytes([signature[-1] ^ 0xFF])},
                signer_id=owner.pk,
            )
        record = services.store_client_record_key(
            org,
            record_uid=record_uid,
            org_env=None,
            grants={owner.pk: sealed},
            signatures={owner.pk: signature},
            signer_id=owner.pk,
        )
        grant = RecordKeyGrant.unscoped.get(record_key=record, user=owner)
        assert grant.signed_by_id == owner.pk and _valid(grant, key_id)
        other_pub = bytes(UserKeys.objects.get(user=other).public_key)
        shared = env.seal(other_pub, key_id, record_key)
        with pytest.raises(services.InvalidKeyMaterialError, match="firma"):  # firmó otro
            services.store_client_record_grant(
                record,
                other.pk,
                shared,
                signature=signing.sign(owner_private, signing.grant_message(key_id, other.pk, shared)),
                signer_id=other.pk,
            )
        with pytest.raises(services.InvalidKeyMaterialError, match="firma"):  # firma sin firmante
            services.store_client_record_grant(record, other.pk, shared, signature=b"x" * 64)
        services.store_client_record_grant(
            record,
            other.pk,
            shared,
            signature=signing.sign(owner_private, signing.grant_message(key_id, other.pk, shared)),
            signer_id=owner.pk,
        )
        assert _valid(RecordKeyGrant.unscoped.get(record_key=record, user=other), key_id)


def test_e2e_requires_a_person_signature(
    make_org: Callable[..., Organization], make_member: Callable[..., User]
) -> None:
    org = make_org(mode=Organization.Mode.MULTI, encryption=Organization.Encryption.E2E)
    user, _ = _member(org, make_member)
    with pytest.raises(services.InvalidKeyMaterialError, match="firma"):
        services.require_signatures(org, {user.pk: b"x"}, None)
    services.require_signatures(org, {user.pk: b"x"}, {user.pk: b"y"})
    standard = make_org()
    services.require_signatures(standard, {user.pk: b"x"}, None)  # estándar: firma el servidor
