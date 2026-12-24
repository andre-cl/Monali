"""Pruebas. SQLite por defecto; MONALI_DATABASE_URL=postgres://... para PostgreSQL."""

import atexit
import shutil
import tempfile

from .base import *  # noqa: F403
from .base import database, env

DEBUG = False
SECRET_KEY = "pruebas-no-es-secreta"  # noqa: S105  # nosec B105
ALLOWED_HOSTS = ["testserver"]
MASTER_KEY = bytes(range(32))
# Adjuntos de prueba en una carpeta temporal que se borra al terminar.
ADJUNTOS_DIR = tempfile.mkdtemp(prefix="monali-adjuntos-")
atexit.register(shutil.rmtree, ADJUNTOS_DIR, ignore_errors=True)
# Cada prueba usa su propia ancla (fixture en tests/conftest.py); esta es solo el respaldo.
AUDITORIA_ANCLA = f"{ADJUNTOS_DIR}/bitacora.ancla"
# Argon2id mínimo: las pruebas no necesitan resistir fuerza bruta.
KDF_OPSLIMIT = 1
KDF_MEMLIMIT = 8192
DATABASES = database(
    env.str("MONALI_DATABASE_URL", "la URL de la base de datos", default="sqlite:///test.sqlite3")
)
if str(DATABASES["default"]["ENGINE"]).endswith("sqlite3"):
    # En archivo y no en memoria: las pruebas de concurrencia abren varias conexiones (hilos)
    # y necesitan el candado normal de SQLite (WAL + busy_timeout), no el de caché compartida.
    _TEST_DIR = tempfile.mkdtemp(prefix="monali-pruebas-")
    atexit.register(shutil.rmtree, _TEST_DIR, ignore_errors=True)
    DATABASES["default"]["TEST"] = {"NAME": f"{_TEST_DIR}/test.sqlite3"}
# Hash rápido: las pruebas no necesitan resistir fuerza bruta.
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}

env.validate()
