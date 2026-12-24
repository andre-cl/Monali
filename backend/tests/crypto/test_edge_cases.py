"""Casos borde de apps/crypto: entradas malformadas que deben dar un error claro."""

import uuid
from collections.abc import Callable
from typing import Any

import pytest
from django.test import Client

from apps.accounts.models import User
from apps.crypto import envelope as env
from apps.crypto import keys, services
from apps.crypto.envelope import CryptoError
from apps.crypto.models import OrgKey, UserKeys
from apps.orgs.models import Membership, Organization, Role
from apps.orgs.scope import activate
from tests.conftest import make_bundle
from tests.crypto_helpers import server_record

pytestmark = pytest.mark.django_db


@pytest.fixture
def org(make_org: Callable[..., Organization]) -> Organization:
    return make_org()


def _keyed(org: Organization, make_member: Callable[..., User], role: str = Role.ADMIN) -> User:
    user = make_member(org, role)
    services.register_user_keys(user, make_bundle()[0])
    services.grant_org_key(org, user)
    return user


@pytest.mark.parametrize(
    "change",
    [
        {"publica": 123},
        {"privada": keys.b64e(env.encrypt(keys.random_key(), "otro", b"x"))},
        {"kdf": {"salt": keys.b64e(bytes(16)), "ops": "3", "mem": 8192}},
    ],
)
def test_bundle_type_and_key_id_checks(org: Organization, make_member: Any, change: dict[str, Any]) -> None:
    user = make_member(org)
    with pytest.raises(services.InvalidBundleError):
        services.register_user_keys(user, {**make_bundle()[0], **change})


def test_recovery_verifier_must_be_hex(org: Organization, make_member: Any) -> None:
    user_keys = services.register_user_keys(make_member(org), make_bundle()[0])
    assert not services.recovery_matches(user_keys, "no-es-hex")
    assert str(user_keys) == f"llaves de {user_keys.user_id}"


def test_e2e_org_without_key_cannot_create_one(org: Organization) -> None:
    org.encryption = Organization.Encryption.E2E
    org.save()
    with pytest.raises(CryptoError) as exc:
        services.ensure_org_key(org)
    assert exc.value.code == "modo_e2e"


def test_malformed_rotations(org: Organization, make_member: Any) -> None:
    _keyed(org, make_member)
    key_id = services.new_org_key_id(org)
    cases = [
        {"key_id": key_id, "grants": {"no-es-id": "AAAA"}},
        {"key_id": key_id, "grants": {"1": "***"}},
        {"key_id": key_id, "grants": {str(uid): keys.b64e(b"\x09basura") for uid in [User.objects.get().pk]}},
        {"key_id": "org:999:abc", "grants": {}},
        {"key_id": OrgKey.unscoped.get().key_id, "grants": {}},
    ]
    for case in cases:
        with pytest.raises(services.InvalidKeyMaterialError):
            services.apply_rotation(org, record_rewraps={}, server_env=None, **case)


def test_client_record_without_org_copy_and_non_member_grant(
    org: Organization, make_member: Any, make_org: Callable[..., Organization]
) -> None:
    therapist = _keyed(org, make_member, Role.TERAPEUTA)
    outsider = _keyed(make_org(), make_member)
    uid = uuid.uuid4()
    key_id = keys.record_key_id(uid, 1)
    public = {u.pk: bytes(UserKeys.objects.get(user=u).public_key) for u in (therapist, outsider)}
    with activate(org.pk):
        grants = {therapist.pk: env.seal(public[therapist.pk], key_id, b"k")}
        record = services.store_client_record_key(org, record_uid=uid, org_env=None, grants=grants)
        assert record.org_env is None
        other = uuid.uuid4()
        sealed = env.seal(public[outsider.pk], keys.record_key_id(other, 1), b"k")
        with pytest.raises(services.InvalidKeyMaterialError):
            services.store_client_record_key(
                org, record_uid=other, org_env=None, grants={outsider.pk: sealed}
            )


def test_e2e_revoke_leaves_the_new_version_to_the_client(org: Organization, make_member: Any) -> None:
    therapist = _keyed(org, make_member, Role.TERAPEUTA)
    with activate(org.pk):
        record = server_record(org, grant_to=[therapist])
    org.encryption = Organization.Encryption.E2E
    org.save()
    with activate(org.pk):
        assert services.revoke_record(record, therapist) is None


def test_my_keys_without_org_or_grant(org: Organization, make_member: Any) -> None:
    user = make_member(org)
    services.register_user_keys(user, make_bundle()[0])
    client = Client()
    client.force_login(user)
    assert client.get("/api/crypto/llaves").json()["organizacion"] is None  # miembro sin entrega todavía
    Membership.unscoped.filter(user=user).delete()
    assert client.get("/api/crypto/llaves").json()["organizacion"] is None  # sin organización
