"""Nombre y cédula profesional: salen en el encabezado de los PDF, así que se fijan una vez y ya no cambian.
Después solo se agregan cédulas de posgrado."""

from typing import Any

import pytest

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.orgs.models import Organization
from tests.conftest import post

pytestmark = pytest.mark.django_db


@pytest.fixture
def user(make_org: Any, make_member: Any) -> User:
    user: User = make_member(make_org(mode=Organization.Mode.MONO))
    user.full_name = ""
    user.save()
    return user


@pytest.fixture
def http(client: Any, user: User) -> Any:
    client.force_login(user)
    return client


def test_profile_is_filled_once(http: Any) -> None:
    me = post(http, "/api/auth/perfil", {"nombre": "  Ana Ruiz  ", "cedula": " 1234567 "}).json()
    assert (me["nombre"], me["cedula"]) == ("Ana Ruiz", "1234567")
    assert me["cedulas"] == [{"grado": "licenciatura", "numero": "1234567"}]
    assert AuditEvent.objects.get(action="cuenta.perfil").data == {}
    for body in ({"nombre": "Otra", "cedula": "1234567"}, {"nombre": "Ana Ruiz", "cedula": "7654321"}):
        fixed = post(http, "/api/auth/perfil", body)
        assert (fixed.status_code, fixed.json()["code"]) == (400, "fijo")
    # Mandar lo mismo que ya está no es un cambio.
    assert post(http, "/api/auth/perfil", {"nombre": "Ana Ruiz", "cedula": "1234567"}).status_code == 200
    assert http.get("/api/auth/me").json()["nombre"] == "Ana Ruiz"


def test_empty_professional_id_can_be_added_later_once(http: Any) -> None:
    assert post(http, "/api/auth/perfil", {"nombre": "Ana", "cedula": ""}).json()["cedula"] == ""
    assert (
        post(http, "/api/auth/perfil", {"nombre": "Ana", "cedula": "1234567"}).json()["cedula"] == "1234567"
    )
    assert post(http, "/api/auth/perfil", {"nombre": "Ana", "cedula": ""}).json()["code"] == "fijo"


def test_profile_is_validated(http: Any) -> None:
    bad = post(http, "/api/auth/perfil", {"nombre": "Ana", "cedula": "12-AB"})
    assert (bad.status_code, bad.json()["code"]) == (400, "cedula")
    assert post(http, "/api/auth/perfil", {"nombre": " ", "cedula": ""}).json()["code"] == "nombre"


def test_postgraduate_ids_are_added_never_changed(http: Any) -> None:
    url = "/api/auth/cedulas"
    sin_lic = post(http, url, {"grado": "maestria", "numero": "7654321"})
    assert (sin_lic.status_code, sin_lic.json()["code"]) == (400, "licenciatura")
    post(http, "/api/auth/perfil", {"nombre": "Ana", "cedula": "1234567"})
    assert post(http, url, {"grado": "maestria", "numero": "76-54"}).json()["code"] == "cedula"
    assert post(http, url, {"grado": "licenciatura", "numero": "7654321"}).status_code == 422
    me = post(http, url, {"grado": "maestria", "numero": "7654321"}).json()
    assert me["cedulas"] == [
        {"grado": "licenciatura", "numero": "1234567"},
        {"grado": "maestria", "numero": "7654321"},
    ]
    assert post(http, url, {"grado": "doctorado", "numero": "7654321"}).json()["code"] == "repetida"
    assert AuditEvent.objects.filter(action="cuenta.cedula_alta").count() == 1


def test_documents_show_the_chosen_ids(http: Any, user: User) -> None:
    post(http, "/api/auth/perfil", {"nombre": "Ana", "cedula": "1234567"})
    post(http, "/api/auth/cedulas", {"grado": "doctorado", "numero": "22222222"})
    post(http, "/api/auth/cedulas", {"grado": "especialidad", "numero": "3333333"})
    assert http.get("/api/auth/me").json()["cedula"] == "1234567 (Lic.) · 3333333 (Esp.) · 22222222 (Doct.)"
    url = "/api/auth/cedulas/documentos"
    assert post(http, url, {"modo": "mayor"}).json()["cedula"] == "22222222 (Doct.)"
    me = post(http, url, {"modo": "licenciatura"}).json()
    assert (me["cedula"], me["cedula_documentos"]) == ("1234567", "licenciatura")
    assert post(http, url, {"modo": "otra"}).status_code == 422
    assert AuditEvent.objects.filter(action="cuenta.cedula_documentos").count() == 2
    user.refresh_from_db()
    assert user.cedula_para_documentos() == "1234567"


def test_profile_needs_login(client: Any) -> None:
    assert post(client, "/api/auth/perfil", {"nombre": "Ana", "cedula": ""}).status_code == 401
    assert post(client, "/api/auth/cedulas", {"grado": "maestria", "numero": "1"}).status_code == 401
