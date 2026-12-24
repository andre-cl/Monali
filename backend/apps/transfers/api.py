"""Respaldos: estado, frase y "Respaldar ahora" (admin) y restaurar en el primer arranque."""

import logging
import tempfile
from pathlib import Path
from typing import Any

from django.core.management import CommandError
from django.http import HttpRequest
from django.utils.translation import gettext as _
from ninja import Router, Schema, Status

from apps.audit.services import record
from apps.crypto.envelope import CryptoError
from apps.orgs.api import check_setup_token
from apps.orgs.permissions import DeniedError, public, requires
from apps.transfers import services
from apps.transfers.destinations import describe, destination
from apps.transfers.tasks import respaldar

router = Router(tags=["respaldos"])
log = logging.getLogger(__name__)


class PassphraseIn(Schema):
    frase: str


class TokenIn(Schema):
    token: str


class RestoreIn(Schema):
    token: str
    nombre: str
    frase: str


def _listing() -> dict[str, Any]:
    dest, files, error = destination(), [], ""
    if dest is not None:
        try:
            files = [entry._asdict() for entry in sorted(dest.list(), reverse=True)]
        except Exception:  # boto3, paramiko o el disco: se muestra en pantalla, no es un 500
            log.exception("No se pudo leer el destino de respaldos")
            error = _("No se pudo leer el destino de respaldos. Revisa la conexión y las credenciales.")
    return {"destino": describe(), "archivos": files, "error": error}


@router.get("")
@requires("respaldos.gestionar")
def status(request: HttpRequest) -> dict[str, Any]:
    return {"llave": services.current_key() is not None, **_listing()}


@router.post("/frase")
@requires("respaldos.gestionar")
def set_passphrase(request: HttpRequest, body: PassphraseIn) -> dict[str, Any]:
    try:
        services.set_passphrase(body.frase)
    except ValueError as exc:
        raise DeniedError(422, "frase", str(exc)) from exc
    record("respaldo.frase", request=request)
    return {}


@router.post("", response={202: dict})
@requires("respaldos.gestionar")
def backup_now(request: HttpRequest) -> Status[dict[str, Any]]:
    if destination() is None or services.current_key() is None:
        raise DeniedError(409, "sin_configurar", _("Configura un destino y una frase de respaldo."))
    respaldar.enqueue(request.user.pk)
    record("respaldo.solicitar", request=request)
    return Status(202, {})


@router.post("/bienvenida")
@public
def welcome_listing(request: HttpRequest, body: TokenIn) -> dict[str, Any]:
    check_setup_token(body.token)
    return _listing()


@router.post("/bienvenida/restaurar")
@public
def welcome_restore(request: HttpRequest, body: RestoreIn) -> dict[str, Any]:
    check_setup_token(body.token)
    # shortcut: restauración síncrona dentro de la petición (gunicorn --timeout 300); con
    # respaldos de más de ~1 GB usar `manage.py monali_restaurar`.
    with tempfile.TemporaryDirectory(prefix="monali-descarga-") as tmp:
        path = Path(tmp) / "respaldo"
        try:
            services.fetch(body.nombre, path)
            services.restore(path, body.frase)
        except CryptoError as exc:
            raise DeniedError(422, "frase", services.crypto_message(exc)) from exc
        # CommandError: migrate se detuvo, p. ej. el check E002 de la llave maestra.
        except (services.RestoreError, CommandError) as exc:
            raise DeniedError(422, "restaurar", str(exc)) from exc
        except (ValueError, OSError, services.NotConfiguredError) as exc:
            raise DeniedError(422, "respaldo", _("No se pudo leer ese respaldo del destino.")) from exc
    return {}
