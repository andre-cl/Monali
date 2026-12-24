"""Producción (lo que corre en Docker). Todo lo sensible viene del entorno."""

from pathlib import Path

from config.env import read_master_key

from .base import *  # noqa: F403
from .base import PUBLIC_HOST, PUBLIC_URL, database, env

DEBUG = False
# La clave viene de MONALI_SECRET_KEY o de un archivo (MONALI_SECRET_KEY_FILE). En Docker
# el entrypoint genera /data/secret_key la primera vez, así cualquier `manage.py` la lee.
SECRET_KEY = env.str("MONALI_SECRET_KEY", "la clave secreta de Django", default=None)
if SECRET_KEY is None:
    key_file = env.str("MONALI_SECRET_KEY_FILE", "la ruta a un archivo con la clave", default=None)
    try:
        SECRET_KEY = Path(key_file).read_text().strip() if key_file else None
    except OSError:
        SECRET_KEY = None
    if not SECRET_KEY:
        env.error(
            "MONALI_SECRET_KEY: falta. Define MONALI_SECRET_KEY (mínimo 50 caracteres aleatorios) "
            "o MONALI_SECRET_KEY_FILE con la ruta a un archivo que la contenga"
            + (f" (no se pudo leer {key_file})." if key_file else ".")
        )
ALLOWED_HOSTS = env.list("MONALI_ALLOWED_HOSTS", "la lista de dominios o IPs desde los que se abre Monali")
if ALLOWED_HOSTS is not None:
    # El HEALTHCHECK de Docker llama a 127.0.0.1 desde dentro del contenedor. Un Host
    # falso con esta IP solo produce enlaces hacia la máquina de quien lo envía.
    ALLOWED_HOSTS.append("127.0.0.1")
DATABASES = database(env.str("MONALI_DATABASE_URL", "la URL de la base de datos"))
# Cifra lo que el servidor debe poder leer (capa administrativa, secretos TOTP y, en modo
# estándar, la copia de la llave de organización). Respáldala aparte de la base de datos.
MASTER_KEY = read_master_key(env)
CSRF_TRUSTED_ORIGINS = env.list("MONALI_CSRF_TRUSTED_ORIGINS", "orígenes https de confianza", default=[])
if PUBLIC_URL:  # la dirección del paciente ya dice qué host y qué origen aceptar
    ALLOWED_HOSTS = [*(ALLOWED_HOSTS or []), PUBLIC_HOST]
    CSRF_TRUSTED_ORIGINS = [*CSRF_TRUSTED_ORIGINS, PUBLIC_URL]

if SECRET_KEY is not None and len(SECRET_KEY) < 50:
    env.error("MONALI_SECRET_KEY: es muy corta; usa al menos 50 caracteres aleatorios.")

# MONALI_HTTPS=false solo para una red local sin certificado. Con un proxy inverso
# (Caddy, Traefik) que termina TLS, déjalo en true.
HTTPS = env.bool("MONALI_HTTPS", "si Monali se sirve detrás de HTTPS", default=True)
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = HTTPS
# ASVS B-06: `__Host-` hace que el navegador exija Secure, Path=/ y sin Domain; un subdominio no
# puede plantarlas. Sin HTTPS el navegador las rechazaría. La SPA lee los dos nombres (client.ts).
SESSION_COOKIE_NAME = "__Host-sessionid" if HTTPS else "sessionid"
CSRF_COOKIE_NAME = "__Host-csrftoken" if HTTPS else "csrftoken"
SECURE_SSL_REDIRECT = HTTPS
SECURE_HSTS_SECONDS = 31_536_000 if HTTPS else 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = HTTPS
SECURE_HSTS_PRELOAD = False
# La lista de precarga HSTS compromete a todo el dominio y sus subdominios para siempre.
# En self-hosted el dominio es de quien instala, así que no lo decidimos por él.
SILENCED_SYSTEM_CHECKS = ["security.W021"]
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_REDIRECT_EXEMPT = [r"^health$"]  # el healthcheck interno habla HTTP
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
SESSION_COOKIE_HTTPONLY = True
X_FRAME_OPTIONS = "DENY"

env.validate()
