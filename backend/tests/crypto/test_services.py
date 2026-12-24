"""Jerarquía de llaves en el servidor: modo estándar, rotación, revocación y cambio a E2E."""

import uuid
from collections.abc import Callable
from dataclasses import dataclass

import pytest

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.crypto import envelope as env
from apps.crypto import keys, services
from apps.crypto.envelope import CryptoError
from apps.crypto.master import decrypt_server
from apps.crypto.models import OrgKey, OrgKeyGrant, RecordKey, RecordKeyGrant, UserKeys
from apps.orgs.models import Membership, Organization, Role
from apps.orgs.scope import activate
from tests.crypto_helpers import grant_via_org_copy, server_record

PASSWORD = "clave-sintetica-de-prueba-123"  # nosec B105


@dataclass
class Client:
    """Lo que tiene el navegador de un usuario: su par X25519 descifrado."""

    user: User
    public: bytes
    private: bytes

    def org_key(self, org: Organization) -> bytes:
        grant = OrgKeyGrant.unscoped.get(organization=org, user=self.user)
        return env.open_sealed(self.public, self.private, bytes(grant.env))

    def record_key(self, record: RecordKey) -> bytes:
        grant = RecordKeyGrant.unscoped.filter(record_key=record, user=self.user).first()
        if grant is not None:
            return env.open_sealed(self.public, self.private, bytes(grant.env))
        if record.org_env is None:
            raise LookupError("sin entrega y sin copia de organización")
        return env.decrypt(
            self.org_key(record.organization), bytes(record.org_env), keys.record_context(record.key_id)
        )


@pytest.fixture
def org(make_org: Callable[..., Organization]) -> Organization:
    return make_org(mode=Organization.Mode.MULTI)


@pytest.fixture
def member(org: Organization, make_member: Callable[..., User]) -> Callable[..., Client]:
    def make(role: str = Role.TERAPEUTA, target: Organization = org) -> Client:
        user = make_member(target, role)
        bundle, _secrets = keys.build_user_bundle(PASSWORD, ops=1, mem=8192)
        services.register_user_keys(user, bundle)
        master = keys.derive_master(PASSWORD, keys.b64d(bundle["kdf"]["salt"]), 1, 8192)
        private = env.decrypt(
            keys.subkey(master, keys.WRAP), keys.b64d(bundle["privada"]), keys.PRIVATE_KEY_CONTEXT
        )
        services.grant_org_key(target, user)
        return Client(user, keys.b64d(bundle["publica"]), private)

    return make


def test_register_rejects_bad_bundles(org: Organization, make_member: Callable[..., User]) -> None:
    user = make_member(org)
    good, _ = keys.build_user_bundle(PASSWORD, ops=1, mem=8192)
    bad_cases = [
        {**good, "publica": keys.b64e(b"x" * 31)},
        {**good, "privada": "AAAA"},
        {**good, "recuperacion": good["publica"]},
        {**good, "kdf": {**good["kdf"], "ops": 0}},
        {**good, "kdf": {**good["kdf"], "salt": keys.b64e(b"x")}},
        {**good, "verificador_recuperacion": "zz"},
        {**good, "acceso": "corta"},
        {k: v for k, v in good.items() if k != "publica"},
        {k: v for k, v in good.items() if k != "firma_publica"},
        {**good, "firma_publica": keys.b64e(b"x" * 31)},
        {**good, "firma_prueba": keys.b64e(b"\x00" * 64)},  # no prueba tener la privada
        {**good, "firma_prueba": "x"},  # base64 que no decodifica
    ]
    for bundle in bad_cases:
        with pytest.raises(services.InvalidBundleError):
            services.register_user_keys(user, bundle)
    assert not UserKeys.objects.exists()


def test_standard_mode_server_and_members_share_the_org_key(
    org: Organization, member: Callable[..., Client]
) -> None:
    admin = member(Role.ADMIN)
    other = member()
    server_key = services.org_key_for_server(org)
    assert admin.org_key(org) == server_key == other.org_key(org)
    assert AuditEvent.objects.filter(action="crypto.org_llave_alta", organization_id=org.pk).exists()


def test_record_keys_grant_and_org_copy(org: Organization, member: Callable[..., Client]) -> None:
    admin, therapist, supervisor = member(Role.ADMIN), member(), member(Role.SUPERVISOR)
    receptionist = member(Role.RECEPCIONISTA)
    with activate(org.pk):
        record = server_record(org, grant_to=[therapist.user])
        assert therapist.record_key(record) == admin.record_key(record)  # por la copia de la organización
        grant_via_org_copy(record, supervisor.user)
        # La recepcionista nunca accede a la capa clínica.
        with pytest.raises(services.InvalidKeyMaterialError):
            grant_via_org_copy(record, receptionist.user)
        with pytest.raises(services.InvalidKeyMaterialError):
            server_record(org, grant_to=[receptionist.user])
    assert RecordKeyGrant.unscoped.filter(record_key=record).count() == 2
    data = env.encrypt(therapist.record_key(record), record.key_id, b"nota", "record:nota")
    assert env.decrypt(supervisor.record_key(record), data, "record:nota") == b"nota"


def test_private_record_without_org_copy(org: Organization, member: Callable[..., Client]) -> None:
    admin, therapist = member(Role.ADMIN), member()
    with activate(org.pk):
        record = server_record(org, grant_to=[therapist.user], org_copy=False)
        assert record.org_env is None
        with pytest.raises(CryptoError) as exc:
            grant_via_org_copy(record, admin.user)
    assert exc.value.code == "sin_copia"
    therapist.record_key(record)


def test_removed_member_cannot_open_new_records(org: Organization, member: Callable[..., Client]) -> None:
    admin, leaving = member(Role.ADMIN), member()
    old_org_key = leaving.org_key(org)
    with activate(org.pk):
        old_record = server_record(org, grant_to=[leaving.user])
        with pytest.raises(ValueError, match="miembro"):
            services.revoke_org_access(org, leaving.user)  # primero se borra la membresía
        Membership.unscoped.filter(user=leaving.user).delete()
        services.revoke_org_access(org, leaving.user)
        new_record = server_record(org)
    assert not OrgKeyGrant.unscoped.filter(user=leaving.user).exists()
    assert not RecordKeyGrant.unscoped.filter(user=leaving.user).exists()
    # Aunque guardó la llave vieja de la organización, no abre lo creado después de la rotación.
    with pytest.raises(CryptoError):
        env.decrypt(old_org_key, bytes(new_record.org_env), keys.record_context(new_record.key_id))
    # Los demás siguen leyendo todo, también lo anterior a la rotación.
    old_record.refresh_from_db()
    assert admin.record_key(old_record) and admin.record_key(new_record)
    assert OrgKey.unscoped.filter(organization=org).count() == 1


def test_revoke_record_creates_a_new_version(org: Organization, member: Callable[..., Client]) -> None:
    member(Role.ADMIN)
    stays, leaves = member(), member()
    with activate(org.pk):
        v1 = server_record(org, grant_to=[stays.user, leaves.user])
        v2 = services.revoke_record(v1, leaves.user)
        private = server_record(org, grant_to=[stays.user, leaves.user], org_copy=False)
        # Sin copia de organización el servidor no tiene la llave: queda pendiente para un cliente.
        assert services.revoke_record(private, leaves.user) is None
    private.refresh_from_db()
    assert private.rotation_needed
    assert v2 is not None
    assert (v2.record_uid, v2.version) == (v1.record_uid, 2)
    assert stays.record_key(v2) != stays.record_key(v1)
    assert not RecordKeyGrant.unscoped.filter(user=leaves.user).exists()
    assert not RecordKeyGrant.unscoped.filter(record_key=v2, user=leaves.user).exists()


def _client_rotation(org: Organization, admin: Client) -> dict[str, object]:
    """Lo que haría el navegador del admin en modo E2E: llave nueva, entregas y re-cifrado."""
    old = admin.org_key(org)
    new = keys.random_key()
    key_id = services.new_org_key_id(org)
    grants = {
        str(uk.user_id): keys.b64e(env.seal(bytes(uk.public_key), key_id, new))
        for uk in UserKeys.objects.filter(user__memberships__organization=org)
    }
    rewraps = {}
    for record in RecordKey.unscoped.filter(organization=org, org_env__isnull=False):
        context = keys.record_context(record.key_id)
        plain = env.decrypt(old, bytes(record.org_env), context)
        rewraps[str(record.pk)] = keys.b64e(env.encrypt(new, key_id, plain, context))
    return {"key_id": key_id, "grants": grants, "record_rewraps": rewraps}


def test_switch_to_e2e_server_can_no_longer_decrypt(org: Organization, member: Callable[..., Client]) -> None:
    admin, therapist = member(Role.ADMIN), member()
    with activate(org.pk):
        record = server_record(org)
    content = env.encrypt(admin.record_key(record), record.key_id, b"CANARIO-7731", "record:nota")
    services.switch_to_e2e(org, **_client_rotation(org, admin))  # type: ignore[arg-type]
    org.refresh_from_db()
    record.refresh_from_db()
    assert org.encryption == Organization.Encryption.E2E
    assert OrgKey.unscoped.get(organization=org).server_env is None
    with pytest.raises(CryptoError) as exc:
        services.org_key_for_server(org)
    assert exc.value.code == "modo_e2e"
    # Prueba explícita: el único camino de la llave maestra a los datos era la copia del
    # servidor, y ya no existe. Ni la llave maestra abre la llave del expediente ni el contenido.
    assert not OrgKey.unscoped.filter(server_env__isnull=False).exists()
    for blob, context in [
        (bytes(record.org_env), keys.record_context(record.key_id)),
        (content, "record:nota"),
    ]:
        with pytest.raises(CryptoError):
            decrypt_server(blob, context)
    # Los miembros sí.
    assert env.decrypt(therapist.record_key(record), content, "record:nota") == b"CANARIO-7731"
    with activate(org.pk), pytest.raises(CryptoError):
        server_record(org)  # en E2E la llave de expediente la crea el cliente


def test_rotation_must_cover_every_member_and_record(
    org: Organization, member: Callable[..., Client]
) -> None:
    admin = member(Role.ADMIN)
    member()
    with activate(org.pk):
        server_record(org)
    rotation = _client_rotation(org, admin)
    missing_member = {**rotation, "grants": dict(list(rotation["grants"].items())[:1])}  # type: ignore[attr-defined]
    missing_record = {**rotation, "record_rewraps": {}}
    wrong_key_id = {**rotation, "key_id": services.new_org_key_id(org)}
    for bad in (missing_member, missing_record, wrong_key_id):
        with pytest.raises(services.InvalidKeyMaterialError):
            services.apply_rotation(org, server_env=None, **bad)  # type: ignore[arg-type]
    assert OrgKey.unscoped.get(organization=org).server_env is not None


def test_e2e_member_removal_marks_rotation_pending(org: Organization, member: Callable[..., Client]) -> None:
    admin, leaving = member(Role.ADMIN), member()
    services.switch_to_e2e(org, **_client_rotation(org, admin))  # type: ignore[arg-type]
    Membership.unscoped.filter(user=leaving.user).delete()
    services.revoke_org_access(org, leaving.user)
    org.refresh_from_db()
    assert org.key_rotation_pending
    services.apply_rotation(org, server_env=None, **_client_rotation(org, admin))  # type: ignore[arg-type]
    org.refresh_from_db()
    assert not org.key_rotation_pending


def test_e2e_record_from_client(org: Organization, member: Callable[..., Client]) -> None:
    admin, therapist = member(Role.ADMIN), member()
    services.switch_to_e2e(org, **_client_rotation(org, admin))  # type: ignore[arg-type]
    org_key_id = OrgKey.unscoped.get(organization=org).key_id
    record_uid = uuid.uuid4()
    key_id = keys.record_key_id(record_uid, 1)
    record_key = keys.random_key()
    context = keys.record_context(key_id)
    org_env = env.encrypt(admin.org_key(org), org_key_id, record_key, context)
    grants = {therapist.user.pk: env.seal(therapist.public, key_id, record_key)}
    with activate(org.pk):
        record = services.store_client_record_key(org, record_uid=record_uid, org_env=org_env, grants=grants)
        assert therapist.record_key(record) == record_key == admin.record_key(record)
        with pytest.raises(services.InvalidKeyMaterialError):  # sobre cifrado con otra llave de organización
            services.store_client_record_key(
                org,
                record_uid=uuid.uuid4(),
                org_env=env.encrypt(record_key, "org:otra", b"x", context),
                grants={},
            )
        Organization.objects.filter(pk=org.pk).update(key_rotation_pending=True)
        with pytest.raises(CryptoError) as exc:
            services.store_client_record_key(org, record_uid=uuid.uuid4(), org_env=None, grants={})
    assert exc.value.code == "rotacion_pendiente"


def test_removing_a_member_through_the_api_rotates_the_key(
    org: Organization, member: Callable[..., Client], login_as: Callable[[User], object]
) -> None:
    admin, leaving = member(Role.ADMIN), member()
    old_key_id = OrgKey.unscoped.get(organization=org).key_id
    membership = Membership.unscoped.get(user=leaving.user)
    response = login_as(admin.user).delete(f"/api/org/miembros/{membership.pk}")  # type: ignore[attr-defined]
    assert response.status_code == 200
    assert OrgKey.unscoped.get(organization=org).key_id != old_key_id
    assert not OrgKeyGrant.unscoped.filter(user=leaving.user).exists()
    assert admin.org_key(org)
