import pytest

from apps.crypto import envelope as env
from apps.crypto import keys
from apps.crypto.envelope import CryptoError

FAST = {"ops": 1, "mem": 8192}  # parámetros mínimos: solo para que las pruebas sean rápidas


def test_master_key_is_deterministic_and_salted() -> None:
    salt = bytes(16)
    a = keys.derive_master("contraseña", salt, **FAST)
    assert a == keys.derive_master("contraseña", salt, **FAST)
    assert a != keys.derive_master("contraseña", bytes([1]) * 16, **FAST)
    # NFC: la misma contraseña escrita con caracteres combinados da la misma llave.
    assert a == keys.derive_master("contraseña", salt, **FAST)


def test_subkeys_are_independent() -> None:
    master = bytes(32)
    access, wrap = keys.access_key(master), keys.subkey(master, keys.WRAP)
    assert len(access) == 64 and int(access, 16) >= 0
    assert bytes.fromhex(access) != wrap


def test_recovery_encoding_roundtrip_and_typos() -> None:
    key = keys.random_key()
    text = keys.encode_recovery(key)
    assert len(text.split("-")) == 13
    assert keys.decode_recovery(text) == key
    assert keys.decode_recovery(text.lower().replace("-", " ")) == key
    assert keys.decode_recovery(keys.recovery_qr(key)) == key
    for bad in ["ABCD", "!!!!", "A" * 53]:
        with pytest.raises(CryptoError) as exc:
            keys.decode_recovery(bad)
        assert exc.value.code == "formato"


def test_user_bundle_opens_with_password_and_with_recovery_key() -> None:
    bundle, secrets = keys.build_user_bundle("una-clave-larga-123", ops=1, mem=8192)
    salt = keys.b64d(bundle["kdf"]["salt"])
    master = keys.derive_master("una-clave-larga-123", salt, **FAST)
    assert bundle["acceso"] == keys.access_key(master)
    public = keys.b64d(bundle["publica"])
    private = env.decrypt(
        keys.subkey(master, keys.WRAP), keys.b64d(bundle["privada"]), keys.PRIVATE_KEY_CONTEXT
    )
    recovery = keys.decode_recovery(secrets["recuperacion"])
    by_recovery = env.decrypt(recovery, keys.b64d(bundle["recuperacion"]), keys.PRIVATE_KEY_CONTEXT)
    assert private == by_recovery
    assert bundle["verificador_recuperacion"] == keys.recovery_verifier(recovery)
    sealed = env.seal(public, "k", b"hola")
    assert env.open_sealed(public, private, sealed) == b"hola"
