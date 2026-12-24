"""Los vectores de spec/crypto-vectors.json, del lado de Python. vitest corre los mismos."""

import json
import uuid
from typing import Any

import pytest

from apps.crypto import envelope as env
from apps.crypto import keys, signing
from apps.crypto.envelope import CryptoError
from apps.crypto.vectors import PATH, build, deterministic

VECTORS: dict[str, Any] = json.loads(PATH.read_text())


def test_file_matches_the_generator() -> None:
    assert {k: VECTORS[k] for k in ("kdf", "aead", "signing", "recovery")} == deterministic()

    # Todo menos lo que usa la sealed box (lleva una llave efímera al azar) se regenera idéntico.
    def stable(vectors: dict[str, Any]) -> dict[str, Any]:
        sealed = {v["envelope"] for v in vectors["sealed"]}
        return {
            **{k: v for k, v in vectors.items() if k != "sealed"},
            "errors": [e for e in vectors["errors"] if e["op"] == "decrypt" and e["envelope"] not in sealed],
        }

    assert stable(build()) == stable(VECTORS)


@pytest.mark.parametrize("v", VECTORS["kdf"], ids=lambda v: f"ops{v['ops']}-mem{v['mem']}")
def test_kdf(v: dict[str, Any]) -> None:
    master = keys.derive_master(v["password"], bytes.fromhex(v["salt"]), v["ops"], v["mem"])
    assert master.hex() == v["master"]
    assert keys.access_key(master) == v["access_key"]
    assert keys.subkey(master, keys.WRAP).hex() == v["wrap_key"]


@pytest.mark.parametrize("v", VECTORS["aead"], ids=lambda v: v["key_id"])
def test_aead(v: dict[str, Any]) -> None:
    data = keys.b64d(v["envelope"])
    assert env.decrypt(bytes.fromhex(v["key"]), data, v["context"]).hex() == v["plaintext"]


@pytest.mark.parametrize("v", VECTORS["sealed"], ids=lambda v: v["key_id"])
def test_sealed(v: dict[str, Any]) -> None:
    data = keys.b64d(v["envelope"])
    assert env.key_id(data) == v["key_id"]
    opened = env.open_sealed(bytes.fromhex(v["public_key"]), bytes.fromhex(v["secret_key"]), data)
    assert opened.hex() == v["plaintext"]


def test_recovery() -> None:
    for v in VECTORS["recovery"]:
        for text in [v["text"], v["qr"], *v["accepted_inputs"]]:
            assert keys.decode_recovery(text).hex() == v["key"]
        assert keys.recovery_verifier(bytes.fromhex(v["key"])) == v["verifier"]


@pytest.mark.parametrize("v", VECTORS["errors"], ids=lambda v: v["code"])
def test_errors(v: dict[str, Any]) -> None:
    data = keys.b64d(v["envelope"])
    with pytest.raises(CryptoError) as exc:
        if v["op"] == "decrypt":
            env.decrypt(bytes.fromhex(v["key"]), data, v["context"])
        else:
            env.open_sealed(bytes.fromhex(v["public_key"]), bytes.fromhex(v["secret_key"]), data)
    assert exc.value.code == v["code"]


@pytest.mark.parametrize("v", VECTORS["signing"])
def test_signing(v: dict[str, Any]) -> None:
    private = bytes.fromhex(v["private_key"])
    sign_public = signing.sign_public(private)
    assert sign_public.hex() == v["sign_public"]
    assert signing.fingerprint(sign_public) == v["fingerprint"]
    public_msg = signing.public_key_message(keys.public_from_private(private))
    assert signing.sign(private, public_msg).hex() == v["public_key_signature"]
    grant, note = v["grant"], v["note"]
    message = signing.grant_message(grant["key_id"], grant["recipient"], keys.b64d(grant["envelope"]))
    assert message.hex() == grant["message"]
    assert signing.sign(private, message).hex() == grant["signature"]
    note_message = signing.note_message(
        uuid.UUID(note["record_uid"]), uuid.UUID(note["note_uid"]), note["rev"], keys.b64d(note["envelope"])
    )
    assert note_message.hex() == note["message"]
    assert signing.verify(sign_public, note_message, bytes.fromhex(note["signature"]))
    att = v["attachment"]
    attachment_message = signing.attachment_message(
        uuid.UUID(att["record_uid"]),
        uuid.UUID(att["note_uid"]),
        None,
        uuid.UUID(att["attachment_uid"]),
        keys.b64d(att["meta"]),
        keys.b64d(att["content"]),
    )
    assert attachment_message.hex() == att["message"]
    assert signing.sign(private, attachment_message).hex() == att["signature"]
    v2 = v["note_v2"]
    listed = [(uuid.UUID(u), bytes.fromhex(s) if s else None) for u, s in v2["attachments"]]
    v2_message = signing.note_message_v2(
        uuid.UUID(note["record_uid"]),
        uuid.UUID(note["note_uid"]),
        note["rev"],
        keys.b64d(note["envelope"]),
        listed,
    )
    assert v2_message.hex() == v2["message"]
    assert signing.verify(sign_public, v2_message, bytes.fromhex(v2["signature"]))
