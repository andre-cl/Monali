"""Lectura y validación de variables de entorno.

Cada setting declara qué variable lee y para qué sirve. Los errores se acumulan y
`validate()` los reporta todos juntos, para que quien instala Monali vea en un solo
mensaje todo lo que falta en lugar de corregir una variable por arranque.

Los mensajes no usan gettext: se generan antes de que Django cargue las traducciones.
"""

import base64
import binascii
import builtins
import os
import secrets
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import dj_database_url
from django.core.exceptions import ImproperlyConfigured

_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off"}
_MISSING: Any = object()


class Env:
    # Los métodos se llaman str/bool/list (como en django-environ); por eso dentro de la
    # clase los tipos se escriben builtins.str, etc.
    def __init__(self, environ: Mapping[builtins.str, builtins.str]) -> None:
        self._environ = environ
        self._errors: builtins.list[builtins.str] = []

    def _raw(self, name: builtins.str, help_text: builtins.str, default: Any) -> builtins.str | None:
        value = self._environ.get(name, "").strip()
        if value:
            return value
        if default is _MISSING:
            self._errors.append(f"  - {name}: falta. Es {help_text}.")
        return None

    def str(self, name: builtins.str, help_text: builtins.str, default: Any = _MISSING) -> Any:
        value = self._raw(name, help_text, default)
        return value if value is not None else (None if default is _MISSING else default)

    def bool(self, name: builtins.str, help_text: builtins.str, default: Any = _MISSING) -> Any:
        value = self._raw(name, help_text, default)
        if value is None:
            return None if default is _MISSING else default
        if value.lower() in _TRUE:
            return True
        if value.lower() in _FALSE:
            return False
        self._errors.append(f"  - {name}: '{value}' no es válido; usa true o false. Es {help_text}.")
        return None

    def int(self, name: builtins.str, help_text: builtins.str, default: Any = _MISSING) -> Any:
        value = self._raw(name, help_text, default)
        if value is None:
            return None if default is _MISSING else default
        if not value.isdigit() or builtins.int(value) == 0:
            self._errors.append(
                f"  - {name}: '{value}' no es válido; usa un entero positivo. Es {help_text}."
            )
            return None
        return builtins.int(value)

    def list(self, name: builtins.str, help_text: builtins.str, default: Any = _MISSING) -> Any:
        value = self._raw(name, help_text, default)
        if value is None:
            return None if default is _MISSING else default
        return [item.strip() for item in value.split(",") if item.strip()]

    def error(self, message: builtins.str) -> None:
        self._errors.append(f"  - {message}")

    def validate(self) -> None:
        # Django reimporta prod.py tras un error, pero base.py queda en caché: no vaciar la
        # lista (se perderían sus errores) y quitar los repetidos de la segunda pasada.
        errors = list(dict.fromkeys(self._errors))
        if errors:
            raise ImproperlyConfigured(
                "Monali no puede arrancar; revisa estas variables de entorno:\n"
                + "\n".join(errors)
                + "\nConsulta .env.example para ver todas las opciones."
            )


def database_from_url(url: str) -> dict[str, Any]:
    """Convierte MONALI_DATABASE_URL en la configuración DATABASES de Django."""
    scheme = url.split("://", 1)[0] if "://" in url else ""
    if scheme == "sqlite":
        config: dict[str, Any] = dict(dj_database_url.parse(url))
        config["OPTIONS"] = {
            # Se ejecuta en cada conexión nueva:
            # WAL deja leer mientras alguien escribe; foreign_keys hace cumplir las
            # relaciones; busy_timeout espera 5 s en vez de fallar si la base está ocupada.
            "init_command": "PRAGMA journal_mode=WAL; PRAGMA foreign_keys=ON; PRAGMA busy_timeout=5000;",
            # Toma el candado de escritura al iniciar la transacción: evita errores
            # "database is locked" cuando web y worker escriben a la vez.
            "transaction_mode": "IMMEDIATE",
        }
        return config
    if scheme in {"postgres", "postgresql"}:
        return dict(dj_database_url.parse(url, conn_max_age=60, conn_health_checks=True))
    raise ImproperlyConfigured(
        f"MONALI_DATABASE_URL: esquema '{scheme or url}' no soportado. "
        "Usa sqlite:////ruta/monali.sqlite3 o postgres://usuario:clave@host:5432/base."
    )


def read_master_key(env: Env, *, generate_at: Path | None = None) -> bytes | None:
    """Llave maestra del servidor (32 bytes, base64url): de MONALI_MASTER_KEY o de un archivo.

    En desarrollo `generate_at` crea el archivo la primera vez. En Docker lo crea el entrypoint.
    """
    help_text = "la llave maestra del servidor (32 bytes en base64url)"
    raw = env.str("MONALI_MASTER_KEY", help_text, default=None)
    if raw is None:
        default = str(generate_at) if generate_at else None
        path = env.str("MONALI_MASTER_KEY_FILE", "la ruta a un archivo con la llave maestra", default=default)
        if path is None:
            env.error(
                "MONALI_MASTER_KEY: falta. Define MONALI_MASTER_KEY o MONALI_MASTER_KEY_FILE "
                "con la ruta a un archivo que la contenga."
            )
            return None
        if generate_at is not None and Path(path) == generate_at and not generate_at.exists():
            generate_at.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(generate_at, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as file:
                file.write(base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode())
        try:
            raw = Path(path).read_text().strip()
        except OSError:
            env.error(f"MONALI_MASTER_KEY_FILE: no se pudo leer {path}.")
            return None
    try:
        key = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
    except (binascii.Error, ValueError):
        key = b""
    if len(key) != 32:
        env.error("MONALI_MASTER_KEY: debe ser una llave de 32 bytes en base64url.")
        return None
    return key
