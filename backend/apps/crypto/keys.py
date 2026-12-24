"""Derivación de llaves y paquete de llaves del usuario.

Esto es lo que hace el CLIENTE (navegador) y está espejado en frontend/src/crypto/keys.ts.
En el servidor solo lo usan `monali_init` (consola del propio servidor) y las pruebas:
el servidor nunca recibe la contraseña ni la llave de cifrado.
"""

import base64
import binascii
import unicodedata
import uuid
from typing import Any

import nacl.hash
import nacl.utils
from nacl import bindings as b
from nacl.encoding import RawEncoder
from nacl.public import PrivateKey

from apps.crypto import envelope as env
from apps.crypto.envelope import CryptoError

SALT_BYTES = 16
AUTH = "monali:auth:v1"
WRAP = "monali:wrap:v1"
RECOVERY = "monali:recovery:v1"
PRIVATE_KEY_CONTEXT = "user-private-key"
RECOVERY_QR_PREFIX = "monali-recovery:v1:"


def b64e(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def b64d(text: str) -> bytes:
    try:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (binascii.Error, ValueError) as exc:
        raise CryptoError("formato") from exc


def record_key_id(record_uid: uuid.UUID, version: int) -> str:
    """key_id de la versión `version` de la llave de un expediente."""
    return f"rec:{record_uid.hex}:{version}"


def record_context(key_id: str) -> str:
    """Contexto de la copia de organización de una llave de expediente."""
    return f"record-key:{key_id}"


def random_key() -> bytes:
    return nacl.utils.random(env.KEY_BYTES)


def new_keypair() -> tuple[bytes, bytes]:
    """(pública, privada) X25519."""
    private = PrivateKey.generate()
    return bytes(private.public_key), bytes(private)


def public_from_private(private: bytes) -> bytes:
    return bytes(PrivateKey(private).public_key)


def derive_master(password: str, salt: bytes, ops: int, mem: int) -> bytes:
    # NFC: la misma contraseña tecleada en distintos sistemas produce los mismos bytes.
    raw = unicodedata.normalize("NFC", password).encode()
    return b.crypto_pwhash_alg(env.KEY_BYTES, raw, salt, ops, mem, b.crypto_pwhash_ALG_ARGON2ID13)


def subkey(master: bytes, label: str) -> bytes:
    """BLAKE2b-256 con llave (crypto_generichash): subllaves independientes por etiqueta."""
    return nacl.hash.blake2b(label.encode(), digest_size=32, key=master, encoder=RawEncoder)


def access_key(master: bytes) -> str:
    """Lo que el cliente manda al servidor en lugar de la contraseña."""
    return subkey(master, AUTH).hex()


def recovery_verifier(recovery_key: bytes) -> str:
    """Prueba de que el cliente tiene la llave de recuperación, sin revelarla."""
    return subkey(recovery_key, RECOVERY).hex()


def encode_recovery(key: bytes) -> str:
    text = base64.b32encode(key).decode().rstrip("=")
    return "-".join(text[i : i + 4] for i in range(0, len(text), 4))


def recovery_qr(key: bytes) -> str:
    return RECOVERY_QR_PREFIX + encode_recovery(key)


def decode_recovery(text: str) -> bytes:
    text = text.strip().removeprefix(RECOVERY_QR_PREFIX)
    # Base32 no usa 0 ni 1: se corrigen las confusiones típicas con O e I.
    clean = "".join(text.upper().replace("0", "O").replace("1", "I").split()).replace("-", "")
    try:
        key = base64.b32decode(clean + "=" * (-len(clean) % 8))
    except (binascii.Error, ValueError) as exc:
        raise CryptoError("formato") from exc
    if len(key) != env.KEY_BYTES:
        raise CryptoError("formato")
    return key


def build_user_bundle(
    password: str, ops: int, mem: int, *, recovery_key: bytes | None = None
) -> tuple[dict[str, Any], dict[str, str]]:
    """Alta de un usuario del lado del cliente.

    Devuelve (paquete para el servidor, secretos que solo ve el usuario).
    """
    salt = nacl.utils.random(SALT_BYTES)
    master = derive_master(password, salt, ops, mem)
    public, private = new_keypair()
    recovery_key = recovery_key or random_key()
    bundle = {
        "kdf": {"salt": b64e(salt), "ops": ops, "mem": mem},
        "acceso": access_key(master),
        "publica": b64e(public),
        "privada": b64e(env.encrypt(subkey(master, WRAP), "wrap", private, PRIVATE_KEY_CONTEXT)),
        "recuperacion": b64e(env.encrypt(recovery_key, "recovery", private, PRIVATE_KEY_CONTEXT)),
        "verificador_recuperacion": recovery_verifier(recovery_key),
        **sign_bundle(private),
    }
    return bundle, {"recuperacion": encode_recovery(recovery_key)}


def sign_bundle(private: bytes) -> dict[str, str]:
    """Pública de firma (derivada de la privada), la prueba de que se tiene la privada y la
    firma de la pública X25519 (para que quien la usa sepa que es de quien dice la huella)."""
    from apps.crypto import signing  # signing importa keys

    sign_public = signing.sign_public(private)
    proof = signing.sign(private, signing.possession_message(sign_public))
    binding = signing.sign(private, signing.public_key_message(public_from_private(private)))
    return {"firma_publica": b64e(sign_public), "firma_prueba": b64e(proof), "publica_firma": b64e(binding)}
