"""Cifrado de los archivos de respaldo. Solo libsodium vía PyNaCl.

De la frase del administrador sale (Argon2id) la semilla de un par X25519. El servidor guarda
solo la llave pública: cifra respaldos sin conocer la frase; la frase se pide al restaurar.

    llave guardada (64) = salt(16) | opslimit(8) | memlimit(8) | llave_pública(32)

    archivo = MAGIC(16) | salt | opslimit | memlimit | sealed_box(llave_del_archivo)(80)
              | cabecera secretstream(24) | firma(64)
              | trozos secretstream (CHUNK; el último con TAG_FINAL)

La firma (v2, revisión de las fases 1-3) es Ed25519 del servidor (signing.server_sign, derivada
de la llave maestra) sobre todo lo anterior. Con solo la llave pública cualquiera podía cifrar
un respaldo con una base hecha a su medida; ahora hace falta la llave maestra, que restaurar ya
exige. Firmar la cabecera basta: liga la llave del archivo, y secretstream autentica el resto.
Los v1 (sin firma) se rechazan: se pueden fabricar.

Cada archivo lleva su salt y sus límites: cambiar la frase no impide abrir los viejos con la
frase de entonces. Sin TAG_FINAL el archivo está truncado y se rechaza.
"""

import struct
from typing import BinaryIO

import nacl.exceptions
import nacl.utils
from django.conf import settings
from nacl import bindings as b
from nacl.public import PrivateKey, PublicKey, SealedBox
from nacl.pwhash import argon2id

from apps.crypto import signing
from apps.crypto.envelope import CryptoError

MAGIC = b"MONALI-RESPALDO\x02"
_MAGIC_PREFIX = MAGIC[:-1]
_SIGNED = b"monali:respaldo:v2|"
SIG_BYTES = 64
SALT_BYTES = argon2id.SALTBYTES  # 16
_PARAMS = struct.Struct("<QQ")
KEY_BYTES = SALT_BYTES + _PARAMS.size + 32
_SEALED_BYTES = b.crypto_box_SEALBYTES + b.crypto_secretstream_xchacha20poly1305_KEYBYTES
_SS_HEADER = b.crypto_secretstream_xchacha20poly1305_HEADERBYTES
HEADER_BYTES = len(MAGIC) + SALT_BYTES + _PARAMS.size + _SEALED_BYTES + _SS_HEADER
CHUNK = 64 * 1024
_ABYTES = b.crypto_secretstream_xchacha20poly1305_ABYTES
_FINAL = b.crypto_secretstream_xchacha20poly1305_TAG_FINAL
_MESSAGE = b.crypto_secretstream_xchacha20poly1305_TAG_MESSAGE


def _private_key(frase: str, salt: bytes, ops: int, mem: int) -> PrivateKey:
    return PrivateKey.from_seed(argon2id.kdf(32, frase.encode(), salt, opslimit=ops, memlimit=mem))


def new_key(frase: str) -> bytes:
    """Llave pública + parámetros para guardar en el servidor. Los límites de Argon2id son los
    mismos que ya calibró la instalación para el navegador (MONALI_KDF_*)."""
    salt = nacl.utils.random(SALT_BYTES)
    ops, mem = settings.KDF_OPSLIMIT, settings.KDF_MEMLIMIT
    public = _private_key(frase, salt, ops, mem).public_key.encode()
    return salt + _PARAMS.pack(ops, mem) + public


def encrypt_stream(src: BinaryIO, dst: BinaryIO, key: bytes) -> None:
    params, public = key[:-32], key[-32:]
    file_key = b.crypto_secretstream_xchacha20poly1305_keygen()
    state = b.crypto_secretstream_xchacha20poly1305_state()
    header = MAGIC + params + SealedBox(PublicKey(public)).encrypt(file_key)
    header += b.crypto_secretstream_xchacha20poly1305_init_push(state, file_key)
    dst.write(header + signing.server_sign(_SIGNED + header))
    chunk = src.read(CHUNK)
    while True:
        following = src.read(CHUNK)
        tag = _MESSAGE if following else _FINAL
        dst.write(b.crypto_secretstream_xchacha20poly1305_push(state, chunk, tag=tag))
        if tag == _FINAL:
            return
        chunk = following


def decrypt_stream(src: BinaryIO, dst: BinaryIO, frase: str) -> None:
    """Lanza CryptoError("formato") si no es un respaldo o está incompleto,
    CryptoError("version_desconocida") si es de un formato sin firma (v1),
    CryptoError("firma") si no lo creó una instalación con esta llave maestra y
    CryptoError("autenticacion") si la frase no es la correcta o algo se alteró."""
    header = src.read(HEADER_BYTES)
    if len(header) != HEADER_BYTES or not header.startswith(_MAGIC_PREFIX):
        raise CryptoError("formato")
    if not header.startswith(MAGIC):
        raise CryptoError("version_desconocida")
    if not signing.verify(signing.server_sign_public(), _SIGNED + header, src.read(SIG_BYTES)):
        raise CryptoError("firma")
    pos = len(MAGIC)
    salt = header[pos : pos + SALT_BYTES]
    ops, mem = _PARAMS.unpack_from(header, pos + SALT_BYTES)
    pos += SALT_BYTES + _PARAMS.size
    state = b.crypto_secretstream_xchacha20poly1305_state()
    try:
        file_key = SealedBox(_private_key(frase, salt, ops, mem)).decrypt(header[pos : pos + _SEALED_BYTES])
        b.crypto_secretstream_xchacha20poly1305_init_pull(state, header[pos + _SEALED_BYTES :], file_key)
        while True:
            chunk = src.read(CHUNK + _ABYTES)
            if not chunk:
                raise CryptoError("formato")  # se acabó el archivo antes del trozo final
            message, tag = b.crypto_secretstream_xchacha20poly1305_pull(state, chunk)
            dst.write(message)
            if tag == _FINAL:
                break
    except (nacl.exceptions.CryptoError, nacl.exceptions.RuntimeError) as error:
        raise CryptoError("autenticacion") from error
    if src.read(1):
        raise CryptoError("formato")
