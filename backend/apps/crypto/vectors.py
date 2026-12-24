"""Genera spec/crypto-vectors.json: `uv run python -m apps.crypto.vectors`.

Los mismos vectores corren en pytest (tests/crypto/test_vectors.py) y en vitest
(frontend/src/crypto/vectors.test.ts). Si cambias el formato, regenera y revisa el diff.
"""

import json
import uuid
from pathlib import Path
from typing import Any

from nacl.public import PrivateKey

from apps.crypto import envelope as env
from apps.crypto import keys, signing

PATH = Path(__file__).resolve().parents[3] / "spec" / "crypto-vectors.json"

KEY = bytes(range(32))
NONCE = bytes(range(100, 124))
SEALED_SECRET = bytes(range(200, 232))  # privada X25519 fija, solo para vectores


def _kdf(password: str, salt: bytes, ops: int, mem: int) -> dict[str, Any]:
    master = keys.derive_master(password, salt, ops, mem)
    return {
        "password": password,
        "salt": salt.hex(),
        "ops": ops,
        "mem": mem,
        "master": master.hex(),
        "access_key": keys.access_key(master),
        "wrap_key": keys.subkey(master, keys.WRAP).hex(),
    }


def _aead(key_id: str, plaintext: bytes, context: str) -> dict[str, Any]:
    data = env.encrypt(KEY, key_id, plaintext, context, _nonce=NONCE)
    return {
        "key": KEY.hex(),
        "key_id": key_id,
        "nonce": NONCE.hex(),
        "context": context,
        "plaintext": plaintext.hex(),
        "envelope": keys.b64e(data),
    }


def deterministic() -> dict[str, Any]:
    """Todo lo que debe salir idéntico en cualquier implementación."""
    recovery = bytes(range(50, 82))
    text = keys.encode_recovery(recovery)
    return {
        "kdf": [
            _kdf("contraseña", bytes(16), 1, 8192),
            _kdf("contraseña", bytes(16), 1, 8192),  # misma contraseña en forma NFD
            _kdf("una-clave-larga-123", bytes(range(16)), 2, 64 * 1024 * 1024),
        ],
        "aead": [
            _aead("k1", b"", ""),
            _aead("org:7f3a", "Nota clínica de prueba ✓".encode(), "record:42:nota"),
            _aead("wrap", bytes(range(32)), keys.PRIVATE_KEY_CONTEXT),
        ],
        "signing": _signing(),
        "recovery": [
            {
                "key": recovery.hex(),
                "text": text,
                "qr": keys.recovery_qr(recovery),
                "verifier": keys.recovery_verifier(recovery),
                "accepted_inputs": [text.lower().replace("-", " "), text.replace("O", "0").replace("I", "1")],
            }
        ],
    }


def _signing() -> list[dict[str, Any]]:
    private = KEY
    envelope = b"\x01\x02\x07org:7f3asobre-de-prueba"
    record, note = uuid.UUID(int=1), uuid.UUID(int=2)
    sign_public = signing.sign_public(private)
    grant = signing.grant_message("org:7f3a", 42, envelope)
    note_msg = signing.note_message(record, note, 3, envelope)
    attachment = uuid.UUID(int=3)
    attachment_msg = signing.attachment_message(record, note, None, attachment, b"meta", envelope)
    attachment_sig = signing.sign(private, attachment_msg)
    listed = [(attachment, attachment_sig), (uuid.UUID(int=4), None)]
    note_v2_msg = signing.note_message_v2(record, note, 3, envelope, listed)
    return [
        {
            "private_key": private.hex(),
            "sign_public": sign_public.hex(),
            "fingerprint": signing.fingerprint(sign_public),
            "possession_signature": signing.sign(private, signing.possession_message(sign_public)).hex(),
            "public_key_signature": signing.sign(
                private, signing.public_key_message(keys.public_from_private(private))
            ).hex(),
            "grant": {
                "key_id": "org:7f3a",
                "recipient": 42,
                "envelope": keys.b64e(envelope),
                "message": grant.hex(),
                "signature": signing.sign(private, grant).hex(),
            },
            "note": {
                "record_uid": str(record),
                "note_uid": str(note),
                "rev": 3,
                "envelope": keys.b64e(envelope),
                "message": note_msg.hex(),
                "signature": signing.sign(private, note_msg).hex(),
            },
            "attachment": {
                "record_uid": str(record),
                "note_uid": str(note),
                "attachment_uid": str(attachment),
                "meta": keys.b64e(b"meta"),
                "content": keys.b64e(envelope),
                "message": attachment_msg.hex(),
                "signature": attachment_sig.hex(),
            },
            "note_v2": {
                "attachments": [[str(u), sig.hex() if sig else None] for u, sig in listed],
                "message": note_v2_msg.hex(),
                "signature": signing.sign(private, note_v2_msg).hex(),
            },
        }
    ]


def build() -> dict[str, Any]:
    public = bytes(PrivateKey(SEALED_SECRET).public_key)
    sealed = env.seal(public, "org:7f3a", KEY)
    good = env.encrypt(KEY, "k1", b"hola", "ctx", _nonce=NONCE)
    flipped = good[:-1] + bytes([good[-1] ^ 1])
    # Misma entrega con la cabecera cambiada a otra llave del mismo largo: debe rechazarse.
    relabelled = b"\x01\x02\x08org:otra" + sealed[11:]
    return {
        "_comment": "Generado por backend/apps/crypto/vectors.py. No editar a mano.",
        "version": 1,
        **deterministic(),
        "sealed": [
            {
                "public_key": public.hex(),
                "secret_key": SEALED_SECRET.hex(),
                "key_id": "org:7f3a",
                "plaintext": KEY.hex(),
                "envelope": keys.b64e(sealed),
            }
        ],
        "errors": [
            {"op": "decrypt", "key": KEY.hex(), "context": "ctx", "envelope": keys.b64e(e), "code": code}
            for e, code in [
                (flipped, "autenticacion"),
                (b"\x09" + good[1:], "version_desconocida"),
                (good[:1] + b"\x09" + good[2:], "algoritmo_desconocido"),
                (good[:10], "formato"),
                (b"", "formato"),
                (sealed, "algoritmo_incorrecto"),
            ]
        ]
        + [
            {
                "op": "decrypt",
                "key": bytes(32).hex(),
                "context": "ctx",
                "envelope": keys.b64e(good),
                "code": "autenticacion",
            },
            {
                "op": "decrypt",
                "key": KEY.hex(),
                "context": "otro",
                "envelope": keys.b64e(good),
                "code": "autenticacion",
            },
            {
                "op": "open_sealed",
                "public_key": bytes(PrivateKey(KEY).public_key).hex(),
                "secret_key": KEY.hex(),
                "envelope": keys.b64e(sealed),
                "code": "autenticacion",
            },
            {
                "op": "open_sealed",
                "public_key": public.hex(),
                "secret_key": SEALED_SECRET.hex(),
                "envelope": keys.b64e(relabelled),
                "code": "autenticacion",
            },
            {
                "op": "decrypt",
                "key": KEY.hex(),
                "context": "ctx",
                "envelope": keys.b64e(b"\x01\x01\x01\x07" + good[4:]),
                "code": "formato",
            },
        ],
    }


if __name__ == "__main__":
    PATH.write_text(json.dumps(build(), indent=2, ensure_ascii=False) + "\n")
    print(f"Escrito {PATH}")
