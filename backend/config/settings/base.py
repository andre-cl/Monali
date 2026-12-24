"""Settings comunes a todos los entornos. dev/test/prod importan de aquí."""

import os
from ipaddress import ip_network
from pathlib import Path
from urllib.parse import urlsplit

from config.env import Env, database_from_url

BASE_DIR = Path(__file__).resolve().parents[2]  # backend/
REPO_DIR = BASE_DIR.parent

env = Env(os.environ)

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django_tasks",
    "django_tasks_db",
    "django_otp",
    "axes",
    "apps.audit",
    "apps.accounts",
    "apps.orgs",
    "apps.crypto",
    "apps.country_mx",
    "apps.patients",
    "apps.records",
    "apps.templates_engine",
    "apps.assessments",
    "apps.scheduling",
    "apps.transfers",
    "apps.notifications",
    "apps.finance",
    "apps.dashboard",
    "apps.ai",
]

# País de la instalación: elige apps/country_<código>/pack.py (CURP, plazos de conservación…).
COUNTRY = env.str("MONALI_PAIS", "el código de país (paquete apps/country_xx)", default="mx")

# Dirección desde la que el paciente abre los links de pruebas (fase 8c), p. ej.
# https://pruebas.consultorio.mx. Vacía: el link usa el host con el que entró la terapeuta.
PUBLIC_URL = env.str(
    "MONALI_URL_PUBLICA", "la dirección (https://…) desde la que el paciente abre los links", default=""
).rstrip("/")
PUBLIC_HOST = urlsplit(PUBLIC_URL).hostname or ""
if PUBLIC_URL and (urlsplit(PUBLIC_URL).scheme not in ("http", "https") or not PUBLIC_HOST):
    env.error("MONALI_URL_PUBLICA: debe ser una dirección completa, como https://pruebas.consultorio.mx")

AUTH_USER_MODEL = "accounts.User"
# Argon2id primero: es el que se usa para contraseñas nuevas. Los demás solo leen hashes viejos.
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]
# axes primero: rechaza el login de una cuenta bloqueada antes de revisar la contraseña.
AUTHENTICATION_BACKENDS = [
    "axes.backends.AxesStandaloneBackend",
    "django.contrib.auth.backends.ModelBackend",
]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

MIDDLEWARE = [
    # Antes de SecurityMiddleware, que decide con X-Forwarded-Proto si redirigir a HTTPS.
    "config.proxy.ForwardedProtoMiddleware",
    # Antes que WhiteNoise: así también cubre lo que sirve (index.html y los assets).
    "config.csp.ContentSecurityPolicyMiddleware",
    # Antes que WhiteNoise: por la dirección pública solo pasa la página del paciente.
    "apps.assessments.middleware.PublicHostMiddleware",
    "django.middleware.security.SecurityMiddleware",
    # Justo después de SecurityMiddleware: sirve el frontend y los estáticos antes
    # de que el resto de Django procese la petición.
    "whitenoise.middleware.WhiteNoiseMiddleware",
    # CORS de /api/public/v1 por organización; responde el preflight sin llegar a Ninja.
    "apps.scheduling.cors.PublicCorsMiddleware",
    # Antes de leer el cuerpo: un archivo de más no llega a /tmp.
    "apps.records.middleware.UploadSizeLimitMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.accounts.middleware.MaxSessionAgeMiddleware",
    "django_otp.middleware.OTPMiddleware",
    "apps.orgs.middleware.ActiveOrgMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    # Al final, como pide django-axes: convierte un bloqueo en la respuesta de AXES_LOCKOUT_CALLABLE.
    "axes.middleware.AxesMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

# Sesión por cookie (sin JWT en el navegador). MaxSessionAgeMiddleware renueva la caducidad
# una vez por minuto con actividad: SESSION_COOKIE_AGE se vuelve el límite de inactividad.
SESSION_COOKIE_AGE = 60 * env.int(
    "MONALI_SESION_INACTIVIDAD_MINUTOS", "los minutos sin actividad antes de cerrar la sesión", default=30
)
# Vida máxima desde el login aunque haya actividad (ASVS B-05; NIST 800-63B pide 12 h en AAL2).
SESION_MAXIMA_HORAS = env.int(
    "MONALI_SESION_MAXIMA_HORAS", "las horas máximas de una sesión aunque haya actividad", default=12
)
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = False  # la SPA lee la cookie csrftoken y la manda en X-CSRFToken

# Bloqueo por intentos fallidos (django-axes), por combinación de correo + IP.
AXES_FAILURE_LIMIT = env.int(
    "MONALI_LOGIN_MAX_INTENTOS", "los intentos fallidos antes de bloquear", default=5
)
AXES_COOLOFF_TIME = (
    env.int("MONALI_LOGIN_BLOQUEO_MINUTOS", "los minutos que dura un bloqueo", default=15) / 60
)
AXES_LOCKOUT_PARAMETERS = [["username", "ip_address"]]
# Además, por cuenta desde cualquier IP (apps/accounts/lockout.py). Más alto que el de axes para
# que un extraño no bloquee cuentas ajenas con 5 intentos, pero rotar de IP ya no da intentos
# sin límite.
LOGIN_MAX_INTENTOS_CUENTA = env.int(
    "MONALI_LOGIN_MAX_INTENTOS_CUENTA", "los intentos fallidos por cuenta, desde cualquier IP", default=50
)
AXES_USERNAME_FORM_FIELD = "email"
AXES_RESET_ON_SUCCESS = True
AXES_LOCKOUT_CALLABLE = "apps.accounts.lockout.lockout_response"
# Axes y la bitácora toman la IP del cliente igual, también detrás de un proxy.
AXES_CLIENT_IP_CALLABLE = "apps.audit.services.client_ip"

# Proxies inversos de confianza (IPs o CIDR). Solo de ellos se cree X-Forwarded-For.
PROXIES_CONFIABLES = []
for _proxy in env.list(
    "MONALI_PROXIES_CONFIABLES", "la lista de IPs o redes de tus proxies inversos", default=[]
):
    try:
        PROXIES_CONFIABLES.append(ip_network(_proxy, strict=False))
    except ValueError:
        env.error(f"MONALI_PROXIES_CONFIABLES: '{_proxy}' no es una IP ni una red (ej. 172.30.80.0/24).")

# Adjuntos del expediente: bytes ya cifrados por el cliente, guardados tal cual.
ADJUNTOS_DIR = env.str(
    "MONALI_ADJUNTOS_DIR", "la carpeta de adjuntos cifrados", default=str(BASE_DIR / "var" / "adjuntos")
)
ADJUNTO_MAX_MB = env.int("MONALI_ADJUNTO_MAX_MB", "el tamaño máximo de un adjunto en MB", default=10)
# Audio de una sesión a transcribir (fase 13e): solo en memoria. 25 MB, el límite de OpenAI.
TRANSCRIPCION_MAX_MB = env.int(
    "MONALI_TRANSCRIPCION_MAX_MB", "el tamaño máximo del audio a transcribir en MB", default=25
)

# IA en E2E (fase 13d): orígenes a los que el navegador puede llamar directo (Ollama
# local con OLLAMA_ORIGINS). Abren connect-src en la CSP; vacío, todo pasa por el servidor.
IA_NAVEGADOR = env.list(
    "MONALI_IA_NAVEGADOR", "los orígenes de IA local a los que llama el navegador", default=[]
)
for _origen in IA_NAVEGADOR:
    _partes = urlsplit(_origen)
    if _partes.scheme not in {"http", "https"} or not _partes.hostname or _partes.path not in {"", "/"}:
        env.error(f"MONALI_IA_NAVEGADOR: '{_origen}' no es un origen (ej. http://localhost:11434).")
IA_NAVEGADOR = [_o.rstrip("/") for _o in IA_NAVEGADOR]

# Respaldos. Sin destino no hay respaldos programados ni botón "Respaldar ahora".
# Último evento de la bitácora, fuera de la base: detecta que borraron los eventos finales.
AUDITORIA_ANCLA = env.str(
    "MONALI_BITACORA_ANCLA",
    "el archivo donde se ancla el último evento de la bitácora",
    default=str(BASE_DIR / "var" / "bitacora.ancla"),
)
RESPALDO_DESTINO = env.str(
    "MONALI_RESPALDO_DESTINO", "el destino de los respaldos (file://, s3:// o sftp://)", default=""
)
if RESPALDO_DESTINO and RESPALDO_DESTINO.split("://", 1)[0] not in {"file", "s3", "sftp"}:
    env.error(
        f"MONALI_RESPALDO_DESTINO: '{RESPALDO_DESTINO}' no es válido. Usa file:///ruta, "
        "s3://bucket/prefijo o sftp://usuario@host/ruta."
    )
RESPALDO_CONSERVAR = env.int("MONALI_RESPALDO_CONSERVAR", "cuántos respaldos conservar", default=14)
RESPALDO_S3_ENDPOINT = env.str(
    "MONALI_RESPALDO_S3_ENDPOINT", "la URL de un servicio compatible con S3", default=None
)
RESPALDO_SFTP_KEY_FILE = env.str(
    "MONALI_RESPALDO_SFTP_KEY_FILE", "la llave privada SSH para SFTP", default=None
)
RESPALDO_SFTP_KNOWN_HOSTS = env.str(
    "MONALI_RESPALDO_SFTP_KNOWN_HOSTS", "el archivo known_hosts con la huella del servidor SFTP", default=None
)
if RESPALDO_DESTINO.startswith("sftp://") and not RESPALDO_SFTP_KNOWN_HOSTS:
    env.error(
        "MONALI_RESPALDO_SFTP_KNOWN_HOSTS: falta. Con SFTP Monali solo se conecta a un servidor "
        "cuya huella conoce (ssh-keyscan host > known_hosts)."
    )

# Argon2id del lado del cliente: valores para usuarios nuevos y mínimo aceptado.
# `manage.py monali_benchmark_kdf` ayuda a elegirlos. El piso es el "interactive" de libsodium.
# Minutos sin actividad antes de que el navegador olvide las llaves abiertas (pantalla de
# bloqueo). Menor que la sesión: la sesión sigue, pero hay que volver a escribir la contraseña.
BLOQUEO_MINUTOS = env.int(
    "MONALI_BLOQUEO_MINUTOS", "los minutos sin actividad antes de bloquear las llaves", default=10
)
KDF_OPSLIMIT = env.int("MONALI_KDF_OPSLIMIT", "las pasadas de Argon2id del cliente", default=3)
KDF_MEMLIMIT = env.int(
    "MONALI_KDF_MEMLIMIT", "la memoria en bytes de Argon2id del cliente", default=64 * 1024**2
)
if (KDF_OPSLIMIT or 3) < 2 or (KDF_MEMLIMIT or 0) < 64 * 1024**2:
    env.error("MONALI_KDF_OPSLIMIT/MEMLIMIT: el mínimo es 2 pasadas y 67108864 bytes (64 MiB).")

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LANGUAGE_CODE = "es-mx"
LANGUAGES = [("es-mx", "Español (México)"), ("en", "English")]
TIME_ZONE = "America/Mexico_City"
USE_I18N = True
USE_TZ = True

# Estáticos del admin de Django (los recopila collectstatic).
STATIC_URL = "/static/"
STATIC_ROOT = env.str(
    "MONALI_STATIC_ROOT", "la carpeta de collectstatic", default=str(BASE_DIR / "var" / "static")
)
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

# En la base y no en memoria: los workers de gunicorn comparten los límites por IP y las
# soluciones ALTCHA ya usadas. La tabla la crea scheduling/0010 (también tras restaurar).
CACHES = {"default": {"BACKEND": "django.core.cache.backends.db.DatabaseCache", "LOCATION": "monali_cache"}}

# El build de Vite (frontend/dist) se sirve desde la raíz: "/" -> index.html.
WHITENOISE_ROOT = env.str(
    "MONALI_FRONTEND_DIST",
    "la carpeta con el build del frontend",
    default=str(REPO_DIR / "frontend" / "dist"),
)
WHITENOISE_INDEX_FILE = True
# El widget de reservas es un script clásico: ningún archivo necesita CORS.
WHITENOISE_ALLOW_ALL_ORIGINS = False
# WhiteNoise no conoce la extensión del manifiesto de la PWA (fase 12f).
WHITENOISE_MIMETYPES = {".webmanifest": "application/manifest+json"}

# Cola de tareas en la propia base de datos. El worker: manage.py db_worker
TASKS = {"default": {"BACKEND": "django_tasks_db.DatabaseBackend"}}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
    # Presidio anota cada análisis en INFO; el texto clínico nunca debe acercarse a los registros.
    "loggers": {"presidio-analyzer": {"level": "WARNING"}},
}


def database(url: str | None) -> dict[str, dict[str, object]]:
    if url is None:  # la falta ya quedó registrada en env
        return {}
    try:
        return {"default": database_from_url(url)}
    except Exception as exc:  # se reporta junto con las demás variables
        env.error(str(exc))
        return {}
