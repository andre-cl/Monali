"""Cifrado con la llave maestra del servidor (settings.MASTER_KEY).

Solo para lo que el servidor debe poder leer sin que nadie inicie sesión: secretos TOTP,
la capa administrativa (fase 3) y, en modo estándar, la copia de la llave de organización.
"""

import nacl.hash
from django.conf import settings
from nacl.encoding import HexEncoder

from apps.crypto import envelope as env


def server_key_id() -> str:
    # Huella corta de la llave: si algún día se rota, el sobre dice con cuál se cifró.
    return "server:" + nacl.hash.blake2b(settings.MASTER_KEY, digest_size=4, encoder=HexEncoder).decode()


def encrypt_server(plaintext: bytes, context: str) -> bytes:
    return env.encrypt(settings.MASTER_KEY, server_key_id(), plaintext, context)


def decrypt_server(data: bytes, context: str) -> bytes:
    return env.decrypt(settings.MASTER_KEY, data, context)
