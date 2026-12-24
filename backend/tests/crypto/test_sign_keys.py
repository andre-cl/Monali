"""Pública de firma por usuario (6c): alta con prueba de posesión, se conserva al recuperar,
y las cuentas anteriores a 6c la suben una vez."""

from collections.abc import Callable

import pytest
from django.test import Client

from apps.accounts.models import User
from apps.crypto import envelope as env
from apps.crypto import keys, services, signing
from apps.crypto.models import UserKeys
from apps.orgs.models import Organization
from tests.conftest import PASSWORD, post

pytestmark = pytest.mark.django_db


def _private(bundle: dict[str, object]) -> bytes:
    kdf = bundle["kdf"]
    assert isinstance(kdf, dict)
    master = keys.derive_master(PASSWORD, keys.b64d(kdf["salt"]), kdf["ops"], kdf["mem"])
    wrapped = keys.b64d(str(bundle["privada"]))
    private: bytes = env.decrypt(keys.subkey(master, keys.WRAP), wrapped, keys.PRIVATE_KEY_CONTEXT)
    return private


def test_bundle_carries_the_sign_key_derived_from_the_private(
    make_org: Callable[..., Organization], make_member: Callable[..., User]
) -> None:
    user = make_member(make_org())
    bundle, _secrets = keys.build_user_bundle(PASSWORD, 1, 8192)
    stored = services.register_user_keys(user, bundle)
    assert bytes(stored.sign_public_key) == signing.sign_public(_private(bundle))
    # Re-registrar (recuperación) con OTRA llave de firma no se permite: debe conservarse.
    other, _ = keys.build_user_bundle(PASSWORD, 1, 8192)
    with pytest.raises(services.InvalidBundleError, match="firma"):
        swapped = {**bundle, "firma_publica": other["firma_publica"], "firma_prueba": other["firma_prueba"]}
        services.register_user_keys(user, swapped)


def test_sign_key_upload_needs_keys(
    make_org: Callable[..., Organization], make_member: Callable[..., User]
) -> None:
    client = Client()
    client.force_login(make_member(make_org()))  # sin paquete de llaves
    _public, private = keys.new_keypair()
    sign_public = signing.sign_public(private)
    body = {
        "firma_publica": keys.b64e(sign_public),
        "firma_prueba": keys.b64e(signing.sign(private, signing.possession_message(sign_public))),
    }
    assert post(client, "/api/crypto/firma", body).status_code == 404
    assert post(client, "/api/crypto/firma", keys.sign_bundle(private)).status_code == 404


def test_accounts_from_before_6c_upload_their_sign_key_once(
    make_org: Callable[..., Organization], make_member: Callable[..., User]
) -> None:
    user = make_member(make_org())
    bundle, _secrets = keys.build_user_bundle(PASSWORD, 1, 8192)
    services.register_user_keys(user, bundle)
    UserKeys.objects.filter(user=user).update(sign_public_key=None)  # como una cuenta de antes
    client = Client()
    client.force_login(user)
    assert client.get("/api/crypto/llaves").json()["firma_publica"] is None
    private = _private(bundle)
    sign_public = signing.sign_public(private)
    proof = signing.sign(private, signing.possession_message(sign_public))
    bad = {"firma_publica": keys.b64e(sign_public), "firma_prueba": keys.b64e(b"\x00" * 64)}
    assert post(client, "/api/crypto/firma", bad).json()["code"] == "firma"
    good = {"firma_publica": keys.b64e(sign_public), "firma_prueba": keys.b64e(proof)}
    assert post(client, "/api/crypto/firma", good).status_code == 200
    assert post(client, "/api/crypto/firma", good).status_code == 200  # repetir la misma: sin efecto
    _other_public, other_private = keys.new_keypair()
    other_public = signing.sign_public(other_private)
    other = {
        "firma_publica": keys.b64e(other_public),
        "firma_prueba": keys.b64e(signing.sign(other_private, signing.possession_message(other_public))),
    }
    assert post(client, "/api/crypto/firma", other).status_code == 409  # no se reemplaza
    mine = client.get("/api/crypto/llaves").json()
    assert mine["firma_publica"] == keys.b64e(sign_public)
    assert mine["firma_servidor"] == keys.b64e(signing.server_sign_public())
    assert mine["cifrado"] == "standard"


def test_public_key_is_signed_with_the_sign_key(
    make_org: Callable[..., Organization], make_member: Callable[..., User]
) -> None:
    """Revisión fases 1-3, ALTA-1: la pública X25519 la cubre la firma, y con ella la huella."""
    user = make_member(make_org())
    bundle, _secrets = keys.build_user_bundle(PASSWORD, 1, 8192)
    stored = services.register_user_keys(user, bundle)
    message = signing.public_key_message(bytes(stored.public_key))
    assert signing.verify(bytes(stored.sign_public_key), message, bytes(stored.public_key_signature))
    without = {k: v for k, v in bundle.items() if k != "publica_firma"}
    with pytest.raises(services.InvalidBundleError):
        services.register_user_keys(user, without)
    other, _ = keys.build_user_bundle(PASSWORD, 1, 8192)
    with pytest.raises(services.InvalidBundleError, match="publica"):
        services.register_user_keys(user, {**bundle, "publica_firma": other["publica_firma"]})
    with pytest.raises(services.InvalidBundleError, match="publica"):
        services.register_user_keys(user, {**bundle, "publica_firma": "x"})  # base64 que no decodifica


def test_accounts_without_public_key_signature_upload_it_once(
    make_org: Callable[..., Organization], make_member: Callable[..., User]
) -> None:
    user = make_member(make_org())
    bundle, _secrets = keys.build_user_bundle(PASSWORD, 1, 8192)
    services.register_user_keys(user, bundle)
    UserKeys.objects.filter(user=user).update(public_key_signature=None)  # cuenta de antes
    client = Client()
    client.force_login(user)
    assert client.get("/api/crypto/llaves").json()["publica_firma"] is None
    private = _private(bundle)
    good = keys.sign_bundle(private)
    forged = {**good, "publica_firma": keys.b64e(b"\x00" * 64)}
    assert post(client, "/api/crypto/firma", forged).json()["code"] == "publica"
    assert post(client, "/api/crypto/firma", good).status_code == 200
    assert client.get("/api/crypto/llaves").json()["publica_firma"] == good["publica_firma"]
    assert post(client, "/api/crypto/firma", forged).status_code == 200  # ya la tiene: sin efecto


def test_colleagues_public_keys_come_with_their_signature(
    make_org: Callable[..., Organization], make_member: Callable[..., User]
) -> None:
    org = make_org()
    user = make_member(org, role="admin")
    bundle, _secrets = keys.build_user_bundle(PASSWORD, 1, 8192)
    services.register_user_keys(user, bundle)
    client = Client()
    client.force_login(user)
    [colleague] = client.get("/api/crypto/publicas").json()
    assert colleague["publica_firma"] == bundle["publica_firma"]
    [member] = client.get("/api/crypto/org").json()["miembros"]
    assert member["firma"] == bundle["firma_publica"]
    assert member["publica_firma"] == bundle["publica_firma"]


def test_handing_out_keys_is_audited(
    make_org: Callable[..., Organization], make_member: Callable[..., User]
) -> None:
    """Revisión fases 1-3, BAJA-6: estas llaves abren datos de pacientes (regla 5)."""
    from apps.audit.models import AuditEvent

    user = make_member(make_org(), role="admin")
    services.register_user_keys(user, keys.build_user_bundle(PASSWORD, 1, 8192)[0])
    client = Client()
    client.force_login(user)
    client.get("/api/crypto/llaves")
    client.get("/api/crypto/org")
    actions = set(AuditEvent.objects.filter(actor_id=user.pk).values_list("action", flat=True))
    assert {"crypto.llaves", "crypto.org_estado"} <= actions
