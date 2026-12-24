import pytest
from django.contrib.auth import authenticate, get_user_model
from django.test import RequestFactory

from config.settings import base

pytestmark = pytest.mark.django_db


def test_user_logs_in_with_email_case_insensitive() -> None:
    user = get_user_model().objects.create_user("Ana@Ejemplo.MX", "una-clave-larga-123")
    assert user.email == "ana@ejemplo.mx"
    assert user.password != "una-clave-larga-123"
    assert (
        authenticate(RequestFactory().post("/"), email="ANA@ejemplo.mx", password="una-clave-larga-123")
        == user
    )


def test_email_is_required() -> None:
    with pytest.raises(ValueError):
        get_user_model().objects.create_user("", "x")


def test_real_settings_hash_with_argon2id() -> None:
    assert base.PASSWORD_HASHERS[0] == "django.contrib.auth.hashers.Argon2PasswordHasher"
