"""Sobre cifrado v1: el único formato con el que Monali guarda o entrega datos cifrados.

    version(1) | alg(1) | len(key_id)(1) | key_id(ascii) | nonce(24, solo alg 1) | ciphertext

alg 1: XChaCha20-Poly1305-IETF. El AAD es la cabecera + el contexto de quien llama, así
       un texto cifrado no se puede mover a otra fila ni cambiarle el key_id.
alg 2: sealed box X25519 (crypto_box_seal), para entregar una llave a un usuario. La
       sealed box no admite AAD, así que la cabecera va también DENTRO del texto cifrado
       y se compara al abrir: nadie puede cambiarle el key_id a una entrega.

El mismo formato está en frontend/src/crypto/envelope.ts; spec/crypto-vectors.json
comprueba que ambos lados producen y aceptan exactamente los mismos bytes.
"""

from typing import NamedTuple

import nacl.exceptions
import nacl.utils
from nacl import bindings as b

VERSION = 1
ALG_AEAD = 1
ALG_SEALED = 2
KEY_BYTES = b.crypto_aead_xchacha20poly1305_ietf_KEYBYTES  # 32
NONCE_BYTES = b.crypto_aead_xchacha20poly1305_ietf_NPUBBYTES  # 24
_MIN_BODY = {
    ALG_AEAD: NONCE_BYTES + b.crypto_aead_xchacha20poly1305_ietf_ABYTES,
    ALG_SEALED: b.crypto_box_SEALBYTES,
}


class CryptoError(Exception):
    """Error al abrir un sobre. `code` es estable y lo comparten Python y TypeScript:
    formato, version_desconocida, algoritmo_desconocido, algoritmo_incorrecto, autenticacion."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class Envelope(NamedTuple):
    alg: int
    key_id: str
    header: bytes
    nonce: bytes
    ciphertext: bytes


def _valid_key_id(raw: bytes) -> bool:
    # ASCII imprimible (0x20-0x7e), igual que en envelope.ts.
    return 0 < len(raw) < 256 and all(0x20 <= c <= 0x7E for c in raw)


def _header(alg: int, key_id: str) -> bytes:
    raw = key_id.encode("utf-8")
    if not _valid_key_id(raw):
        raise ValueError("key_id debe tener entre 1 y 255 caracteres ASCII imprimibles.")
    return bytes([VERSION, alg, len(raw)]) + raw


def parse(data: bytes) -> Envelope:
    if len(data) < 3:
        raise CryptoError("formato")
    if data[0] != VERSION:
        raise CryptoError("version_desconocida")
    alg = data[1]
    if alg not in _MIN_BODY:
        raise CryptoError("algoritmo_desconocido")
    end = 3 + data[2]
    if data[2] == 0 or len(data) < end + _MIN_BODY[alg]:
        raise CryptoError("formato")
    if not _valid_key_id(data[3:end]):
        raise CryptoError("formato")
    key_id = data[3:end].decode("ascii")
    nonce_end = end + (NONCE_BYTES if alg == ALG_AEAD else 0)
    return Envelope(alg, key_id, data[:end], data[end:nonce_end], data[nonce_end:])


def key_id(data: bytes) -> str:
    """Qué llave abre este sobre (para buscarla antes de descifrar)."""
    return parse(data).key_id


def encrypt(
    key: bytes, key_id: str, plaintext: bytes, context: str = "", *, _nonce: bytes | None = None
) -> bytes:
    if len(key) != KEY_BYTES:
        raise ValueError("La llave debe medir 32 bytes.")
    header = _header(ALG_AEAD, key_id)
    # _nonce solo lo usa apps/crypto/vectors.py para generar vectores fijos.
    nonce = _nonce if _nonce is not None else nacl.utils.random(NONCE_BYTES)
    ciphertext = b.crypto_aead_xchacha20poly1305_ietf_encrypt(
        plaintext, header + context.encode(), nonce, key
    )
    return header + nonce + ciphertext


def decrypt(key: bytes, data: bytes, context: str = "") -> bytes:
    env = parse(data)
    if env.alg != ALG_AEAD:
        raise CryptoError("algoritmo_incorrecto")
    try:
        return b.crypto_aead_xchacha20poly1305_ietf_decrypt(
            env.ciphertext, env.header + context.encode(), env.nonce, key
        )
    except (nacl.exceptions.CryptoError, nacl.exceptions.TypeError) as exc:
        raise CryptoError("autenticacion") from exc


def seal(public_key: bytes, key_id: str, plaintext: bytes) -> bytes:
    header = _header(ALG_SEALED, key_id)
    return header + b.crypto_box_seal(header + plaintext, public_key)


def open_sealed(public_key: bytes, secret_key: bytes, data: bytes) -> bytes:
    env = parse(data)
    if env.alg != ALG_SEALED:
        raise CryptoError("algoritmo_incorrecto")
    try:
        opened = b.crypto_box_seal_open(env.ciphertext, public_key, secret_key)
    except (nacl.exceptions.CryptoError, nacl.exceptions.TypeError) as exc:
        raise CryptoError("autenticacion") from exc
    if not opened.startswith(env.header):  # le cambiaron la cabecera (key_id) por fuera
        raise CryptoError("autenticacion")
    return opened[len(env.header) :]
