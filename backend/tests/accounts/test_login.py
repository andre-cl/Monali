from collections.abc import Callable
from datetime import timedelta

import pytest
from django.conf import settings
from django.contrib.sessions.models import Session
from django.test import Client
from django.utils import timezone

from apps.accounts.models import User
from apps.accounts.sessions import RENEWED
from apps.audit.models import AuditEvent
from apps.orgs.models import Organization
from tests.conftest import PASSWORD, post


@pytest.fixture
def user(make_org: Callable[..., Organization], make_member: Callable[..., User]) -> User:
    return make_member(make_org())


def _login(client: Client, email: str, password: str = PASSWORD) -> object:
    return post(client, "/api/auth/login", {"email": email, "password": password})


def test_login_sets_httponly_session_and_audits(client: Client, user: User) -> None:
    response = _login(client, user.email.upper())
    assert response.status_code == 200  # type: ignore[attr-defined]
    body = response.json()  # type: ignore[attr-defined]
    assert body["email"] == user.email
    assert body["rol"] == "admin"
    assert body["requiere_2fa"] is False
    assert client.cookies[settings.SESSION_COOKIE_NAME]["httponly"]
    assert AuditEvent.objects.filter(action="auth.login", actor_id=user.pk).exists()


def test_wrong_password_is_401_and_audited(client: Client, user: User) -> None:
    assert _login(client, user.email, "mala").status_code == 401  # type: ignore[attr-defined]
    assert AuditEvent.objects.get(action="auth.login_fallido").data == {"email": user.email}


def test_lockout_after_max_attempts_even_with_case_tricks(client: Client, user: User) -> None:
    for i in range(settings.AXES_FAILURE_LIMIT):
        email = user.email.upper() if i % 2 else user.email
        _login(client, email, "mala")
    response = _login(client, user.email)  # contraseña correcta, pero ya bloqueado
    assert response.status_code == 429  # type: ignore[attr-defined]
    assert response.json()["code"] == "bloqueado"  # type: ignore[attr-defined]
    assert AuditEvent.objects.filter(action="auth.bloqueo").exists()


def test_session_expires_after_inactivity(client: Client, user: User) -> None:
    _login(client, user.email)
    response = client.get("/api/auth/me")
    assert response.status_code == 200
    # La actividad renueva la caducidad (una vez por minuto): la cookie dura SESSION_COOKIE_AGE.
    assert response.cookies[settings.SESSION_COOKIE_NAME]["max-age"] == settings.SESSION_COOKIE_AGE
    Session.objects.update(expire_date=timezone.now() - timedelta(seconds=1))
    assert client.get("/api/auth/me").status_code == 401


def test_session_is_renewed_at_most_once_a_minute(client: Client, user: User) -> None:
    """Prueba de carga (14d): guardar la sesión en cada petición era un commit más por petición."""
    _login(client, user.email)
    client.get("/api/auth/me")
    second = client.get("/api/auth/me")
    assert settings.SESSION_COOKIE_NAME not in second.cookies  # mismo minuto: no se reescribe
    session = client.session
    session[RENEWED] = (timezone.now() - timedelta(seconds=61)).isoformat()
    session.save()
    renewed = client.get("/api/auth/me")
    assert renewed.cookies[settings.SESSION_COOKIE_NAME]["max-age"] == settings.SESSION_COOKIE_AGE
    expiry = Session.objects.get(session_key=client.session.session_key).expire_date
    assert expiry > timezone.now() + timedelta(seconds=settings.SESSION_COOKIE_AGE - 5)


def test_logout(client: Client, user: User) -> None:
    _login(client, user.email)
    assert post(client, "/api/auth/logout").status_code == 200
    assert client.get("/api/auth/me").status_code == 401
    assert AuditEvent.objects.filter(action="auth.logout", actor_id=user.pk).exists()


def test_new_account_kdf_parameters(db: None) -> None:
    """Para crear una cuenta (asistente, invitación) el navegador deriva con los parámetros vigentes."""
    assert Client().get("/api/auth/kdf/nuevo").json() == {
        "ops": settings.KDF_OPSLIMIT,
        "mem": settings.KDF_MEMLIMIT,
    }


def test_me_says_when_to_lock_the_keys(
    make_org: Callable[..., Organization], make_member: Callable[..., User]
) -> None:
    client = Client()
    client.force_login(make_member(make_org()))
    assert client.get("/api/auth/me").json()["bloqueo_minutos"] == settings.BLOQUEO_MINUTOS == 10


def test_rotating_ip_does_not_bypass_the_per_account_limit(user: User, settings: object) -> None:
    """Revisión fases 1-3, BAJA-2: el bloqueo de axes es por (correo, IP); hay otro por cuenta."""
    settings.LOGIN_MAX_INTENTOS_CUENTA = 6  # type: ignore[attr-defined]
    for i in range(6):
        client = Client(REMOTE_ADDR=f"203.0.113.{i + 1}")
        assert _login(client, user.email, "mala").status_code == 401  # type: ignore[attr-defined]
    response = _login(Client(REMOTE_ADDR="203.0.113.99"), user.email)  # correcta, IP nueva
    assert response.status_code == 429  # type: ignore[attr-defined]
    other = User.objects.create_user("otra@ejemplo.mx", PASSWORD)  # las demás cuentas, intactas
    assert _login(Client(REMOTE_ADDR="203.0.113.99"), other.email).status_code == 200  # type: ignore[attr-defined]
