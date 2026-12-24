"""Sesiones abiertas de una persona (ASVS B-03): verlas y cerrarlas."""

import hashlib
from typing import Any

from django.contrib.sessions.models import Session
from django.http import HttpRequest
from django.utils import timezone

STARTED = "monali_inicio"
AGENT = "monali_navegador"
RENEWED = "monali_renovada"  # última vez que se renovó la caducidad (MaxSessionAgeMiddleware)


def remember_start(request: HttpRequest) -> None:
    """Al iniciar sesión: cuándo y desde qué navegador, para que la persona reconozca cada una."""
    request.session[STARTED] = timezone.now().isoformat()
    request.session[AGENT] = request.META.get("HTTP_USER_AGENT", "")[:200]


def public_id(session_key: str) -> str:
    """Lo que ve la interfaz: nunca la llave de sesión, que basta para suplantar a alguien."""
    return hashlib.sha256(session_key.encode()).hexdigest()[:16]


def sessions_of(user: Any) -> list[tuple[Session, dict[str, Any]]]:
    # shortcut: decodifica todas las sesiones vivas, O(n); basta para un consultorio. Pasar a una
    # tabla por usuario si llega a haber miles. Supone SESSION_ENGINE de base de datos (el de Django).
    found = []
    for session in Session.objects.filter(expire_date__gt=timezone.now()):
        data = session.get_decoded()
        if data.get("_auth_user_id") == str(user.pk):
            found.append((session, data))
    return found


def close_sessions(user: Any, *, keep: str | None = None, only: str | None = None) -> int:
    """Cierra las sesiones de `user` salvo `keep`; con `only`, solo la de ese id público."""
    keys = [
        session.session_key
        for session, _data in sessions_of(user)
        if session.session_key != keep and (only is None or public_id(session.session_key) == only)
    ]
    Session.objects.filter(session_key__in=keys).delete()
    return len(keys)
