"""Reglas del segundo factor compartidas por la API y los permisos."""

from datetime import datetime, timedelta
from typing import Any

from django.http import HttpRequest
from django.utils import timezone
from django_otp import login as otp_login
from django_otp import user_has_device

from apps.audit.services import record

VERIFIED_AT = "monali_factor_verificado"  # cuándo probó el factor por última vez (ASVS B-07)


def is_verified(user: Any) -> bool:
    # OTPMiddleware agrega is_verified(); un usuario recién autenticado en esta petición no lo trae.
    return bool(getattr(user, "is_verified", lambda: False)())


def needs_second_factor(request: HttpRequest) -> bool:
    """True si la sesión aún debe verificar (o inscribir) un segundo factor."""
    user = request.user
    if not user.is_authenticated or is_verified(user):
        return False
    membership = getattr(request, "membership", None)
    org_requires = membership is not None and membership.organization.require_2fa
    # Sin factor confirmado no se pide: así borrar el último factor no deja a nadie fuera.
    return org_requires or (user.require_2fa and bool(user_has_device(user, confirmed=True)))


def can_enroll(request: HttpRequest) -> bool:
    """Inscribir un factor nuevo: sin factor todavía, o cuando el segundo factor no se exige
    (o ya se verificó). Así quien solo tiene la contraseña no se salta un factor exigido.
    """
    user = request.user
    return user.is_authenticated and (
        not user_has_device(user, confirmed=True) or not needs_second_factor(request)
    )


def mark_verified(request: HttpRequest, device: object, method: str) -> None:
    request.session.cycle_key()  # sube de privilegio: id de sesión nuevo
    otp_login(request, device)
    request.session[VERIFIED_AT] = timezone.now().isoformat()
    record("auth.2fa_verificado", request=request, data={"metodo": method})


def verified_recently(request: HttpRequest, minutes: int = 5) -> bool:
    """¿Probó un factor hace poco? Quitar uno o apagar el 2FA lo exige (ASVS B-07, V7.5.1)."""
    at = request.session.get(VERIFIED_AT)
    return at is not None and timezone.now() - datetime.fromisoformat(at) <= timedelta(minutes=minutes)
