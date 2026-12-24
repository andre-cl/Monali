"""Login, sesión y segundo factor (TOTP, códigos de respaldo y passkeys)."""

import hashlib
import hmac
import json
import secrets
import time
from typing import Any, Literal, NoReturn

from axes.handlers.proxy import AxesProxyHandler
from django.conf import settings
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.signals import user_login_failed
from django.db import transaction
from django.http import HttpRequest
from django.middleware.csrf import get_token
from django.utils.translation import gettext as _
from django_otp import devices_for_user, match_token, user_has_device
from django_otp.models import Device
from ninja import Router, Schema
from webauthn import (
    base64url_to_bytes,
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.structs import PublicKeyCredentialDescriptor

from apps.accounts.identity import clean_cedula, clean_identity
from apps.accounts.lockout import account_locked
from apps.accounts.models import BackupCodeDevice, Cedula, CedulaDocs, TOTPDevice, WebAuthnDevice
from apps.accounts.otp import can_enroll, is_verified, mark_verified, needs_second_factor, verified_recently
from apps.accounts.sessions import AGENT, STARTED, close_sessions, public_id, sessions_of
from apps.audit.services import record
from apps.crypto.envelope import CryptoError, seal
from apps.crypto.keys import SALT_BYTES, b64d, b64e
from apps.crypto.models import UserKeys
from apps.crypto.services import (
    InvalidBundleError,
    recovery_matches,
    register_user_keys,
    rewrap_private_key,
)
from apps.orgs.middleware import membership_for
from apps.orgs.permissions import DeniedError, authenticated, public, verified

router = Router(tags=["autenticación"])
_CHALLENGE = "monali_webauthn_challenge"


class LoginIn(Schema):
    email: str
    # La llave de acceso que el navegador deriva de la contraseña, nunca la contraseña.
    password: str


class PasswordIn(Schema):
    actual: str  # llave de acceso de la contraseña actual
    llaves: dict[str, Any]  # kdf, acceso y privada con la contraseña nueva


class CloseSessionIn(Schema):
    id: str | None = None  # sin id: todas las demás


class RecoverStartIn(Schema):
    email: str
    verificador: str


class RecoverIn(Schema):
    email: str
    verificador: str
    reto: str  # el reto del paso 1, ya abierto con la llave privada (base64url)
    llaves: dict[str, Any]


class CodeIn(Schema):
    codigo: str


class SwitchIn(Schema):
    activo: bool


class DeviceIn(Schema):
    id: str


class ProfileIn(Schema):
    nombre: str
    cedula: str = ""


class CedulaIn(Schema):
    grado: Literal["especialidad", "maestria", "doctorado"]
    numero: str


class CedulaDocsIn(Schema):
    modo: CedulaDocs


class PasskeyIn(Schema):
    credential: dict[str, Any]
    nombre: str = ""


def _bad_request(code: str, message: str) -> DeniedError:
    return DeniedError(400, code, message)


def _require_enroll(request: HttpRequest) -> None:
    if not can_enroll(request):
        raise DeniedError(403, "2fa_requerida", _("Verifica tu segundo factor antes de agregar otro."))


def _require_recent_factor(request: HttpRequest) -> None:
    if not verified_recently(request):
        raise DeniedError(
            403, "reautenticar", _("Confirma con tu segundo factor antes de quitar protección a tu cuenta.")
        )


def _me(request: HttpRequest) -> dict[str, Any]:
    user: Any = request.user
    membership = request.membership  # type: ignore[attr-defined]
    org = membership.organization if membership else None
    return {
        "email": user.email,
        "nombre": user.full_name,
        "cedula": user.cedula_para_documentos(),
        "cedulas": [{"grado": grado, "numero": numero} for grado, numero in user.cedulas()],
        "cedula_documentos": user.cedula_documentos,
        "requiere_2fa": needs_second_factor(request),
        "segundo_factor_activo": user.require_2fa,
        "puede_inscribir_2fa": can_enroll(request),
        "organizacion": (
            {
                "id": org.pk,
                "nombre": org.name,
                "modo": org.mode,
                "color": org.brand_color,
                "logo": bool(org.logo_mime),
            }
            if org
            else None
        ),
        "rol": membership.role if membership else None,
        "bloqueo_minutos": settings.BLOQUEO_MINUTOS,
        "factores": [
            {"id": d.persistent_id, "tipo": d._meta.model_name, "nombre": d.name}
            for d in devices_for_user(user)
        ],
    }


@router.get("/csrf")
@public
def csrf(request: HttpRequest) -> dict[str, str]:
    get_token(request)  # el middleware CSRF pone la cookie csrftoken en la respuesta
    return {}


@router.get("/kdf")
@public
def kdf(request: HttpRequest, email: str) -> dict[str, Any]:
    """Sal y parámetros de Argon2id para que el navegador derive las llaves antes del login.

    Si el correo no existe responde una sal falsa pero estable: no revela quién tiene cuenta.
    """
    email = email.strip().lower()
    user_keys = UserKeys.objects.filter(user__email=email).first()
    if user_keys is not None:
        return {"salt": b64e(bytes(user_keys.kdf_salt)), "ops": user_keys.kdf_ops, "mem": user_keys.kdf_mem}
    fake = hmac.new(settings.SECRET_KEY.encode(), f"kdf:{email}".encode(), hashlib.sha256).digest()
    return {"salt": b64e(fake[:SALT_BYTES]), "ops": settings.KDF_OPSLIMIT, "mem": settings.KDF_MEMLIMIT}


@router.get("/kdf/nuevo")
@public
def kdf_new(request: HttpRequest) -> dict[str, int]:
    """Parámetros de Argon2id para una cuenta nueva (asistente, invitación, recuperación)."""
    return {"ops": settings.KDF_OPSLIMIT, "mem": settings.KDF_MEMLIMIT}


_RECOVERY = "monali_recovery"
RECOVERY_SECONDS = 300


def _recovery_user(request: HttpRequest, email: str, verifier: str) -> UserKeys:
    """Usuario con ese correo y verificador; si no, cuenta un fallo para django-axes."""
    credentials = {"email": email}
    if account_locked(email) or not AxesProxyHandler.is_allowed(request, credentials):
        raise DeniedError(429, "bloqueado", _("Demasiados intentos fallidos. Espera unos minutos."))
    user_keys = UserKeys.objects.select_related("user").filter(user__email=email).first()
    if user_keys is None or not recovery_matches(user_keys, verifier):
        _recovery_failed(request, email)
    return user_keys


def _recovery_failed(request: HttpRequest, email: str) -> NoReturn:
    # Cuenta como intento fallido para django-axes y queda en la bitácora.
    user_login_failed.send(sender=__name__, credentials={"email": email}, request=request)
    raise DeniedError(401, "recuperacion", _("Correo o llave de recuperación incorrectos."))


@router.post("/recuperar/inicio")
@public
def recover_start(request: HttpRequest, body: RecoverStartIn) -> dict[str, str]:
    """Paso 1 de la recuperación con el kit.

    Devuelve la privada cifrada con la llave de recuperación y un reto sellado a la llave
    pública del usuario. Solo quien abre su privada (con el kit) puede leer el reto.
    """
    email = body.email.strip().lower()
    user_keys = _recovery_user(request, email, body.verificador)
    challenge = secrets.token_bytes(32)
    request.session[_RECOVERY] = {
        "user": user_keys.user_id,
        "reto": hashlib.sha256(challenge).hexdigest(),
        "vence": time.time() + RECOVERY_SECONDS,
    }
    return {
        "recuperacion": b64e(bytes(user_keys.recovery_env)),
        "reto": b64e(seal(bytes(user_keys.public_key), "reto", challenge)),
    }


@router.post("/recuperar")
@public
def recover(request: HttpRequest, body: RecoverIn) -> dict[str, str]:
    """Paso 2: contraseña nueva con el reto resuelto.

    El paquete nuevo conserva la MISMA llave pública y trae una llave de recuperación NUEVA:
    el kit usado deja de servir. Un verificador filtrado no basta: hay que abrir el reto.
    """
    email = body.email.strip().lower()
    user_keys = _recovery_user(request, email, body.verificador)
    pending = request.session.pop(_RECOVERY, None)
    try:
        answer = hashlib.sha256(b64d(body.reto)).hexdigest()
    except CryptoError:
        answer = ""
    if (
        not pending
        or pending["user"] != user_keys.user_id
        or pending["vence"] < time.time()
        or not hmac.compare_digest(answer, pending["reto"])
    ):
        _recovery_failed(request, email)
    if body.llaves.get("publica") != b64e(bytes(user_keys.public_key)):
        raise DeniedError(400, "llaves", _("El paquete debe conservar la misma llave pública."))
    if recovery_matches(user_keys, str(body.llaves.get("verificador_recuperacion", ""))):
        raise DeniedError(
            400, "llaves", _("Genera una llave de recuperación nueva; la usada ya no debe servir.")
        )
    user = user_keys.user
    with transaction.atomic():
        try:
            register_user_keys(user, body.llaves)
        except InvalidBundleError as exc:
            raise DeniedError(400, "llaves", _("El paquete de llaves no es válido.")) from exc
        user.set_password(body.llaves["acceso"])  # cierra las sesiones abiertas con la anterior
        user.save(update_fields=["password"])
        record("auth.recuperacion", request=request, actor_id=user.pk)
    return {}


@router.post("/contrasena")
@verified
def change_password(request: HttpRequest, body: PasswordIn) -> dict[str, str]:
    """Cambio de contraseña con la actual (ASVS B-01). El navegador vuelve a envolver la MISMA
    privada; el kit de recuperación sigue sirviendo. Las demás sesiones se cierran."""
    user: Any = request.user
    credentials = {"email": user.email}
    if account_locked(user.email) or not AxesProxyHandler.is_allowed(request, credentials):
        raise DeniedError(429, "bloqueado", _("Demasiados intentos fallidos. Espera unos minutos."))
    if not user.check_password(body.actual):
        # Como un login fallido: cuenta para django-axes y queda en la bitácora.
        user_login_failed.send(sender=__name__, credentials=credentials, request=request)
        raise DeniedError(400, "actual", _("La contraseña actual no es correcta."))
    with transaction.atomic():
        try:
            access = rewrap_private_key(user, body.llaves)
        except InvalidBundleError as exc:
            raise DeniedError(400, "llaves", _("El paquete de llaves no es válido.")) from exc
        user.set_password(access)  # el hash nuevo invalida las demás sesiones
        user.save(update_fields=["password"])
        record("auth.contrasena", request=request)
    update_session_auth_hash(request, user)  # esta sí sigue abierta
    return {}


@router.get("/sesiones")
@verified
def list_sessions(request: HttpRequest) -> list[dict[str, Any]]:
    current = request.session.session_key
    return [
        {
            "id": public_id(session.session_key),
            "inicio": data.get(STARTED, ""),
            "navegador": data.get(AGENT, ""),
            "actual": session.session_key == current,
        }
        for session, data in sessions_of(request.user)
    ]


@router.post("/sesiones/cerrar")
@verified
def close_other_sessions(request: HttpRequest, body: CloseSessionIn | None = None) -> dict[str, int]:
    """Cierra una sesión propia (por id) o todas las demás. La actual se cierra con «Salir»."""
    only = body.id if body else None
    closed = close_sessions(request.user, keep=request.session.session_key, only=only)
    if only and not closed:
        raise DeniedError(404, "no_existe", _("Esa sesión ya no está abierta."))
    record("auth.sesiones_cerradas", request=request, data={"cerradas": closed})
    return {"cerradas": closed}


@router.post("/login")
@public
def login_view(request: HttpRequest, body: LoginIn) -> dict[str, Any]:
    # Minúsculas antes de authenticate: axes cuenta intentos por correo exacto.
    email = body.email.strip().lower()
    if account_locked(email):
        raise DeniedError(429, "bloqueado", _("Demasiados intentos fallidos. Espera unos minutos."))
    user = authenticate(request, email=email, password=body.password)
    if user is None:
        # Si axes bloqueó, su middleware reemplaza esta respuesta por la de bloqueo (429).
        raise DeniedError(401, "credenciales", _("Correo o contraseña incorrectos."))
    login(request, user)
    request.membership = membership_for(user)  # type: ignore[attr-defined]
    return _me(request)


@router.post("/logout")
@authenticated
def logout_view(request: HttpRequest) -> dict[str, str]:
    logout(request)
    return {}


@router.get("/me")
@authenticated
def me(request: HttpRequest) -> dict[str, Any]:
    return _me(request)


@router.post("/perfil")
@verified
def profile(request: HttpRequest, body: ProfileIn) -> dict[str, Any]:
    """Nombre y cédula profesional: salen en el encabezado de los PDF. Se llenan una vez y quedan fijos;
    lo vacío (cuentas de antes o de recepción) se puede llenar después, también una sola vez."""
    user: Any = request.user
    name, cedula = clean_identity(body.nombre, body.cedula, cedula_required=False)
    if (user.full_name and name != user.full_name) or (
        user.professional_id and cedula != user.professional_id
    ):
        raise _bad_request("fijo", _("El nombre y la cédula no se pueden cambiar."))
    if (name, cedula) != (user.full_name, user.professional_id):
        user.full_name, user.professional_id = name, cedula
        user.save(update_fields=["full_name", "professional_id"])
        record("cuenta.perfil", request=request, obj=user)
    return _me(request)


@router.post("/cedulas")
@verified
def add_cedula(request: HttpRequest, body: CedulaIn) -> dict[str, Any]:
    """Cédula de especialidad, maestría o doctorado: solo se agrega, nunca se cambia."""
    user: Any = request.user
    if not user.professional_id:
        raise _bad_request("licenciatura", _("Primero registra tu cédula de licenciatura."))
    numero = clean_cedula(body.numero)
    if numero in {n for _grado, n in user.cedulas()}:
        raise _bad_request("repetida", _("Esa cédula ya está registrada."))
    cedula = Cedula.objects.create(user=user, grado=body.grado, numero=numero)
    record("cuenta.cedula_alta", request=request, obj=cedula, data={"grado": body.grado})
    return _me(request)


@router.post("/cedulas/documentos")
@verified
def cedula_documents(request: HttpRequest, body: CedulaDocsIn) -> dict[str, Any]:
    """Qué cédulas salen en PDF y consentimientos: todas, la de licenciatura o la de mayor grado."""
    user: Any = request.user
    user.cedula_documentos = body.modo
    user.save(update_fields=["cedula_documentos"])
    record("cuenta.cedula_documentos", request=request, obj=user, data={"modo": body.modo})
    return _me(request)


@router.post("/2fa/verificar")
@authenticated
def verify(request: HttpRequest, body: CodeIn) -> dict[str, Any]:
    device = match_token(request.user, body.codigo.strip())
    if device is None:
        record("auth.2fa_fallido", request=request)
        raise _bad_request("codigo", _("Código incorrecto."))
    mark_verified(request, device, device._meta.model_name or "")
    return _me(request)


@router.post("/2fa/totp")
@authenticated
def totp_start(request: HttpRequest) -> dict[str, str]:
    _require_enroll(request)
    TOTPDevice.objects.filter(user=request.user, confirmed=False).delete()
    device = TOTPDevice.create_for(request.user)  # type: ignore[arg-type]
    return {"uri": device.config_url}


@router.post("/2fa/totp/confirmar")
@authenticated
def totp_confirm(request: HttpRequest, body: CodeIn) -> dict[str, Any]:
    _require_enroll(request)
    device = TOTPDevice.objects.filter(user=request.user, confirmed=False).last()
    if device is None or not device.verify_token(body.codigo.strip()):
        raise _bad_request("codigo", _("Código incorrecto."))
    device.confirmed = True
    device.save()
    record("auth.2fa_alta", request=request, obj=device)
    mark_verified(request, device, "totp")
    return _me(request)


@router.post("/2fa/respaldo")
@authenticated
def backup_codes(request: HttpRequest) -> dict[str, list[str]]:
    _require_enroll(request)
    device, _created = BackupCodeDevice.objects.get_or_create(
        user=request.user, defaults={"name": "Respaldo"}
    )
    codes = device.generate()
    record("auth.2fa_alta", request=request, obj=device)
    if not is_verified(request.user):
        mark_verified(request, device, "respaldo")
    return {"codigos": codes}


@router.post("/2fa/activar")
@verified
def switch(request: HttpRequest, body: SwitchIn) -> dict[str, Any]:
    """Enciende o apaga pedir el segundo factor al entrar. Apagarlo exige haber probado un factor
    en los últimos minutos (ASVS B-07), además de la sesión verificada de @verified."""
    user: Any = request.user
    if not body.activo:
        _require_recent_factor(request)
    if body.activo and not user_has_device(user, confirmed=True):
        raise _bad_request("sin_factor", _("Agrega un segundo factor antes de activarlo."))
    user.require_2fa = body.activo
    user.save(update_fields=["require_2fa"])
    record("auth.2fa_activado" if body.activo else "auth.2fa_desactivado", request=request)
    return _me(request)


@router.post("/2fa/quitar")
@verified
def remove_device(request: HttpRequest, body: DeviceIn) -> dict[str, str]:
    _require_recent_factor(request)
    device = Device.from_persistent_id(body.id)
    if device is None or device.user_id != request.user.pk:
        raise DeniedError(404, "no_existe", _("No existe ese factor."))
    record("auth.2fa_baja", request=request, obj=device)
    device.delete()
    user: Any = request.user
    if user.require_2fa and not user_has_device(user, confirmed=True):
        # Sin factores el interruptor no tiene efecto; si quedara encendido, el próximo factor
        # que agregue volvería a pedirse sin que lo decida.
        user.require_2fa = False
        user.save(update_fields=["require_2fa"])
        record("auth.2fa_desactivado", request=request)
    return {}


def _rp(request: HttpRequest) -> tuple[str, str]:
    """RP ID y origen desde el Host, que Django ya validó contra ALLOWED_HOSTS."""
    host = request.get_host()
    return host.rsplit(":", 1)[0] if not host.endswith("]") else host, f"{request.scheme}://{host}"


def _passkeys(request: HttpRequest) -> list[WebAuthnDevice]:
    return list(WebAuthnDevice.objects.filter(user=request.user, confirmed=True))


def _pop_challenge(request: HttpRequest) -> bytes:
    challenge = request.session.pop(_CHALLENGE, None)
    if challenge is None:
        raise _bad_request("reto", _("Pide primero las opciones de la llave de acceso."))
    return base64url_to_bytes(challenge)


def _options(request: HttpRequest, options: Any) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(options_to_json(options))
    request.session[_CHALLENGE] = data["challenge"]
    return data


@router.post("/2fa/passkey/registro/opciones")
@authenticated
def passkey_register_options(request: HttpRequest) -> dict[str, Any]:
    _require_enroll(request)
    rp_id, _origin = _rp(request)
    user: Any = request.user
    options = generate_registration_options(
        rp_id=rp_id,
        rp_name="Monali",
        user_name=user.email,
        user_id=str(user.pk).encode(),
        exclude_credentials=[
            PublicKeyCredentialDescriptor(id=bytes(d.credential_id)) for d in _passkeys(request)
        ],
    )
    return _options(request, options)


@router.post("/2fa/passkey/registro")
@authenticated
def passkey_register(request: HttpRequest, body: PasskeyIn) -> dict[str, Any]:
    _require_enroll(request)
    rp_id, origin = _rp(request)
    try:
        result = verify_registration_response(
            credential=body.credential,
            expected_challenge=_pop_challenge(request),
            expected_rp_id=rp_id,
            expected_origin=origin,
        )
    except WebAuthnException as exc:
        raise _bad_request("passkey", _("La llave de acceso no es válida.")) from exc
    device = WebAuthnDevice.objects.create(
        user=request.user,
        name=body.nombre or _("Llave de acceso"),
        credential_id=result.credential_id,
        public_key=result.credential_public_key,
        sign_count=result.sign_count,
        confirmed=True,
    )
    record("auth.2fa_alta", request=request, obj=device)
    mark_verified(request, device, "passkey")
    return _me(request)


@router.post("/2fa/passkey/opciones")
@authenticated
def passkey_options(request: HttpRequest) -> dict[str, Any]:
    rp_id, _origin = _rp(request)
    options = generate_authentication_options(
        rp_id=rp_id,
        allow_credentials=[
            PublicKeyCredentialDescriptor(id=bytes(d.credential_id)) for d in _passkeys(request)
        ],
    )
    return _options(request, options)


@router.post("/2fa/passkey")
@authenticated
def passkey_verify(request: HttpRequest, body: PasskeyIn) -> dict[str, Any]:
    rp_id, origin = _rp(request)
    challenge = _pop_challenge(request)
    try:
        raw_id = base64url_to_bytes(str(body.credential.get("rawId", "")))
    except ValueError as exc:
        raise _bad_request("passkey", _("La llave de acceso no es válida.")) from exc
    device = next((d for d in _passkeys(request) if bytes(d.credential_id) == raw_id), None)
    if device is None:
        raise _bad_request("passkey", _("La llave de acceso no es válida."))
    try:
        result = verify_authentication_response(
            credential=body.credential,
            expected_challenge=challenge,
            expected_rp_id=rp_id,
            expected_origin=origin,
            credential_public_key=bytes(device.public_key),
            credential_current_sign_count=device.sign_count,
        )
    except WebAuthnException as exc:
        record("auth.2fa_fallido", request=request, obj=device)
        raise _bad_request("passkey", _("La llave de acceso no es válida.")) from exc
    device.sign_count = result.new_sign_count
    device.save(update_fields=["sign_count"])
    mark_verified(request, device, "passkey")
    return _me(request)
