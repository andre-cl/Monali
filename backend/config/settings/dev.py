"""Desarrollo local: valores por defecto cómodos. Nunca usar en producción."""

from config.env import read_master_key

from .base import *  # noqa: F403
from .base import BASE_DIR, PUBLIC_HOST, PUBLIC_URL, database, env

DEBUG = True
SECRET_KEY = env.str("MONALI_SECRET_KEY", "la clave secreta", default="dev-inseguro-solo-local")
ALLOWED_HOSTS = env.list("MONALI_ALLOWED_HOSTS", "dominios permitidos", default=["localhost", "127.0.0.1"])
# El proxy de Vite reescribe Host a :8000 y el Origin sigue siendo :5173; sin esto el CSRF rechaza.
CSRF_TRUSTED_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]
if PUBLIC_URL:  # la dirección del paciente ya dice qué host y qué origen aceptar
    ALLOWED_HOSTS = [*(ALLOWED_HOSTS or []), PUBLIC_HOST]
    CSRF_TRUSTED_ORIGINS = [*CSRF_TRUSTED_ORIGINS, PUBLIC_URL]
DATABASES = database(
    env.str(
        "MONALI_DATABASE_URL",
        "la URL de la base de datos",
        default=f"sqlite:///{BASE_DIR / 'var' / 'dev.sqlite3'}",
    )
)
(BASE_DIR / "var").mkdir(exist_ok=True)
MASTER_KEY = read_master_key(env, generate_at=BASE_DIR / "var" / "master_key")

env.validate()
