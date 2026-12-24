"""Firmas Ed25519 (fase 6c). Espejo de frontend/src/crypto/signing.ts.

La llave de firma NO se guarda: su semilla se deriva de la privada X25519 con BLAKE2b con
llave (keys.subkey). Quien abre su privada, con la contraseña o con el kit, tiene también su
llave de firma. El servidor solo guarda la pública de firma.

Lo que se firma son mensajes con prefijo y versión, para que una firma de un tipo nunca
valga para otro: una entrega de llave y una nota firmada.
"""

import hashlib
import uuid
from collections.abc import Iterable

import nacl.hash
from django.conf import settings
from nacl.encoding import HexEncoder
from nacl.exceptions import BadSignatureError
from nacl.signing import SigningKey, VerifyKey

from apps.crypto import keys

SIGN = "monali:sign:v1"
SERVER_SIGN = "monali:server-sign:v1"


def _signing_key(private_key: bytes) -> SigningKey:
    return SigningKey(keys.subkey(private_key, SIGN))


def sign_public(private_key: bytes) -> bytes:
    return bytes(_signing_key(private_key).verify_key)


def sign(private_key: bytes, message: bytes) -> bytes:
    return bytes(_signing_key(private_key).sign(message).signature)


def verify(sign_public_key: bytes, message: bytes, signature: bytes) -> bool:
    try:
        VerifyKey(sign_public_key).verify(message, signature)
    except (BadSignatureError, ValueError, TypeError):
        return False
    return True


def possession_message(sign_public_key: bytes) -> bytes:
    """Al dar de alta la pública de firma, el cliente firma esto: prueba que tiene la privada."""
    return b"monali:alta-firma:v1|" + sign_public_key


def public_key_message(public_key: bytes) -> bytes:
    """La pública X25519 firmada con la de firma: la huella (de la de firma) la cubre también.
    Sin esto, cambiar UserKeys.public_key en la base desviaba las entregas sin que se notara."""
    return b"monali:publica:v1|" + public_key


def grant_message(key_id: str, recipient_id: int, envelope: bytes) -> bytes:
    """Una entrega de llave: qué llave, para quién y exactamente qué sobre."""
    digest = hashlib.sha256(envelope).hexdigest()
    return f"monali:entrega:v1|{key_id}|{recipient_id}|{digest}".encode()


def note_message(record_uid: uuid.UUID, note_uid: uuid.UUID, rev: int, envelope: bytes) -> bytes:
    """Una nota firmada por su autor: qué expediente, qué nota, qué revisión y qué sobre."""
    digest = hashlib.sha256(envelope).hexdigest()
    return f"monali:nota:v1|{record_uid}|{note_uid}|{rev}|{digest}".encode()


def attachment_message(
    record_uid: uuid.UUID,
    note_uid: uuid.UUID | None,
    addendum_uid: uuid.UUID | None,
    attachment_uid: uuid.UUID,
    meta_env: bytes,
    content_env: bytes,
) -> bytes:
    """Un adjunto firmado por quien lo sube: dónde va, y exactamente qué nombre y contenido."""
    meta, content = hashlib.sha256(meta_env).hexdigest(), hashlib.sha256(content_env).hexdigest()
    owner = f"{note_uid or '-'}|{addendum_uid or '-'}"
    return f"monali:adjunto:v1|{record_uid}|{owner}|{attachment_uid}|{meta}|{content}".encode()


def note_message_v2(
    record_uid: uuid.UUID,
    note_uid: uuid.UUID,
    rev: int,
    envelope: bytes,
    attachments: Iterable[tuple[uuid.UUID, bytes | memoryview | None]],
) -> bytes:
    """La nota y las firmas de sus adjuntos: quitar o cambiar uno rompe la de la nota.
    Sin firma (solo datos sintéticos) el adjunto entra como `-`."""
    digest = hashlib.sha256(envelope).hexdigest()
    listed = sorted(
        f"{uid}:{hashlib.sha256(bytes(sig)).hexdigest() if sig else '-'}" for uid, sig in attachments
    )
    return f"monali:nota:v2|{record_uid}|{note_uid}|{rev}|{digest}|{','.join(listed)}".encode()


def _server_key() -> SigningKey:
    # Derivada de la llave maestra: quien solo tiene la base de datos no puede firmar entregas.
    return SigningKey(keys.subkey(settings.MASTER_KEY, SERVER_SIGN))


def server_sign(message: bytes) -> bytes:
    return bytes(_server_key().sign(message).signature)


def server_sign_public() -> bytes:
    return bytes(_server_key().verify_key)


def fingerprint(sign_public_key: bytes) -> str:
    """Huella para comparar en persona: 32 dígitos hex en 8 grupos."""
    digest = nacl.hash.blake2b(sign_public_key, digest_size=16, encoder=HexEncoder).decode()
    return " ".join(digest[i : i + 4] for i in range(0, 32, 4))
