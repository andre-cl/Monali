import pytest
from hypothesis import given
from hypothesis import strategies as st

from apps.crypto import envelope as env
from apps.crypto.envelope import CryptoError
from apps.crypto.keys import new_keypair, random_key

KEY = bytes(range(32))


@given(plaintext=st.binary(max_size=2048), context=st.text(max_size=40))
def test_roundtrip(plaintext: bytes, context: str) -> None:
    data = env.encrypt(KEY, "k1", plaintext, context)
    assert env.key_id(data) == "k1"
    assert env.decrypt(KEY, data, context) == plaintext


def _code(fn: object, *args: object) -> str:
    with pytest.raises(CryptoError) as exc:
        fn(*args)  # type: ignore[operator]
    return exc.value.code


def test_tampered_byte_wrong_key_and_wrong_context_fail_cleanly() -> None:
    data = env.encrypt(KEY, "k1", b"nota clinica", "record:1")
    for i in range(len(data)):
        tampered = bytearray(data)
        tampered[i] ^= 0x01
        assert _code(env.decrypt, KEY, bytes(tampered), "record:1") in {
            "autenticacion",
            "formato",
            "version_desconocida",
            "algoritmo_desconocido",
        }
    assert _code(env.decrypt, random_key(), data, "record:1") == "autenticacion"
    assert _code(env.decrypt, KEY, data, "record:2") == "autenticacion"


def test_unknown_version_and_algorithm() -> None:
    data = env.encrypt(KEY, "k1", b"x")
    assert _code(env.decrypt, KEY, b"\x09" + data[1:]) == "version_desconocida"
    assert _code(env.decrypt, KEY, data[:1] + b"\x09" + data[2:]) == "algoritmo_desconocido"
    assert _code(env.decrypt, KEY, b"") == "formato"
    assert _code(env.decrypt, KEY, data[:2] + b"\x02\xff\xfe" + data[5:]) == "formato"  # key_id no ASCII
    assert _code(env.decrypt, KEY, data[:20]) == "formato"


def test_wrong_operation_for_algorithm() -> None:
    public, secret = new_keypair()
    sealed = env.seal(public, "u1", b"llave")
    assert _code(env.decrypt, KEY, sealed) == "algoritmo_incorrecto"
    assert _code(env.open_sealed, public, secret, env.encrypt(KEY, "k", b"x")) == "algoritmo_incorrecto"


def test_sealed_box_roundtrip_and_wrong_recipient() -> None:
    public, secret = new_keypair()
    other_public, other_secret = new_keypair()
    sealed = env.seal(public, "org:1", b"llave de organizacion")
    assert env.key_id(sealed) == "org:1"
    assert env.open_sealed(public, secret, sealed) == b"llave de organizacion"
    # Cambiarle el key_id a la entrega (mismo largo) la invalida.
    relabelled = sealed[:3] + b"org:2" + sealed[8:]
    assert _code(env.open_sealed, public, secret, relabelled) == "autenticacion"
    assert _code(env.open_sealed, other_public, other_secret, sealed) == "autenticacion"


def test_invalid_key_ids_are_programming_errors() -> None:
    with pytest.raises(ValueError):
        env.encrypt(KEY, "", b"x")
    with pytest.raises(ValueError):
        env.encrypt(KEY, "ñ", b"x")
    with pytest.raises(ValueError):
        env.encrypt(KEY, "a\nb", b"x")
    with pytest.raises(ValueError):
        env.encrypt(KEY, "k" * 256, b"x")
    with pytest.raises(ValueError):
        env.encrypt(b"corta", "k", b"x")


def test_no_nonce_repeats_in_100k_encryptions() -> None:
    nonces = {env.parse(env.encrypt(KEY, "k", b"")).nonce for _ in range(100_000)}
    assert len(nonces) == 100_000
