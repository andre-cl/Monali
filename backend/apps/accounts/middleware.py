"""Renovación y vida máxima de la sesión (ASVS B-05, V7.3.2)."""

from collections.abc import Callable
from datetime import datetime, timedelta

from django.conf import settings
from django.contrib.auth import logout
from django.http import HttpRequest, HttpResponse
from django.utils import timezone

from apps.accounts.sessions import RENEWED, STARTED

# Renovar la caducidad en cada petición era un commit más en cada una (prueba de carga, 14d).
RENEW_EVERY = timedelta(minutes=1)


class MaxSessionAgeMiddleware:
    """Renueva la caducidad (SESSION_COOKIE_AGE desde la última actividad) como mucho una vez por
    minuto, y pone el tope absoluto desde el login con la hora que guarda `remember_start`.
    Va después de AuthenticationMiddleware."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        if request.user.is_authenticated:
            now = timezone.now()
            renewed = request.session.get(RENEWED)
            if renewed is None or now - datetime.fromisoformat(renewed) >= RENEW_EVERY:
                request.session[RENEWED] = now.isoformat()  # modificar la sesión la guarda y renueva
            started = request.session.get(STARTED)
            if started is None:  # sesión abierta antes de guardar la hora: cuenta desde ahora
                request.session[STARTED] = timezone.now().isoformat()
            elif now - datetime.fromisoformat(started) > timedelta(hours=settings.SESION_MAXIMA_HORAS):
                logout(request)  # dispara auth.logout en la bitácora
        return self.get_response(request)
