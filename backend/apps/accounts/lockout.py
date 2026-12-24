from datetime import timedelta
from typing import Any

from axes.models import AccessAttempt
from django.conf import settings
from django.db.models import Sum
from django.http import HttpRequest, JsonResponse
from django.utils import timezone
from django.utils.translation import gettext as _


def lockout_response(request: HttpRequest, response: Any, credentials: Any = None) -> JsonResponse:
    """Respuesta JSON de la SPA cuando django-axes bloquea por intentos fallidos."""
    return JsonResponse(
        {"detail": _("Demasiados intentos fallidos. Espera unos minutos."), "code": "bloqueado"}, status=429
    )


def account_locked(email: str) -> bool:
    """¿Demasiados fallos para este correo sumando todas las IPs, dentro del enfriamiento?"""
    since = timezone.now() - timedelta(hours=settings.AXES_COOLOFF_TIME)
    failures = AccessAttempt.objects.filter(username=email, attempt_time__gte=since).aggregate(
        n=Sum("failures_since_start")
    )["n"]
    return bool((failures or 0) >= settings.LOGIN_MAX_INTENTOS_CUENTA)
