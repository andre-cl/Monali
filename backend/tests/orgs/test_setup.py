from typing import Any

import pytest
from django.core.management import CommandError, call_command
from django.test import Client

from apps.audit.models import AuditEvent
from apps.crypto.models import OrgKey, OrgKeyGrant, UserKeys
from apps.orgs.models import Membership, Organization, Role
from apps.orgs.services import setup_token
from tests.conftest import PASSWORD, make_bundle, post

pytestmark = pytest.mark.django_db


def _setup(token: str, bundle: dict[str, Any] | None = None, /, **extra: Any) -> Any:
    bundle = bundle if bundle is not None else make_bundle()[0]
    body = {
        "token": token,
        "organizacion": "Consultorio",
        "email": "Admin@Ejemplo.mx",
        "llaves": bundle,
        "nombre": "Mariana Sintética",
        "cedula": "1234567",
        **extra,
    }
    return post(Client(), "/api/setup", body)


def test_web_wizard_is_single_use_and_needs_the_token() -> None:
    status = Client().get("/api/setup").json()
    assert status["pendiente"] is True
    assert status["pais_predeterminado"] == "mx"
    assert status["paises"] == ["mx"]
    assert _setup("token-falso").status_code == 403
    assert _setup(setup_token(), {"acceso": "123"}).status_code == 400
    bad = {**make_bundle()[0], "verificador_recuperacion": "x"}
    assert _setup(setup_token(), bad).json()["code"] == "llaves"
    assert not Organization.objects.exists()  # nada queda a medias
    assert _setup(setup_token()).status_code == 200
    member = Membership.unscoped.get()
    assert (member.user.email, member.role, member.organization.mode) == (
        "admin@ejemplo.mx",
        Role.ADMIN,
        "mono",
    )
    assert member.organization.encryption == Organization.Encryption.STANDARD
    assert UserKeys.objects.filter(user=member.user).exists()
    assert OrgKeyGrant.unscoped.get(user=member.user).org_key == OrgKey.unscoped.get()
    assert AuditEvent.objects.filter(action="org.alta", actor_id=member.user_id).exists()
    assert _setup(setup_token()).status_code == 404
    assert Client().get("/api/setup").json()["pendiente"] is False


@pytest.mark.parametrize("field", [{"modo": "otro"}, {"cifrado": "rot13"}, {"pais": "zz"}])
def test_wizard_rejects_unknown_choices(field: dict[str, str]) -> None:
    response = _setup(setup_token(), None, **field)
    assert (response.status_code, response.json()["code"]) == (400, "datos")
    assert not Organization.objects.exists()


def test_wizard_saves_mode_encryption_and_country() -> None:
    assert _setup(setup_token(), modo="multi", cifrado="e2e", pais="mx").status_code == 200
    org = Organization.objects.get()
    assert (org.mode, org.encryption, org.country) == ("multi", "e2e", "mx")
    assert org.require_2fa is True  # ASVS B-02: el asistente exige segundo factor por omisión
    # En E2E la primera llave la crea el navegador del administrador.
    assert not OrgKey.unscoped.exists()
    event = AuditEvent.objects.get(action="org.alta")
    assert event.data == {"modo": "multi", "cifrado": "e2e", "pais": "mx", "segundo_factor": True}


def test_wizard_fixes_name_and_professional_id() -> None:
    """Quien instala en modo consultorio es quien atiende: su cédula es obligatoria."""
    for extra in ({"nombre": " "}, {"cedula": ""}, {"cedula": "12-AB"}):
        response = _setup(setup_token(), None, **extra)
        field = "nombre" if "nombre" in extra else "cedula"
        assert (response.status_code, response.json()["code"]) == (400, field)
    assert not Organization.objects.exists()
    assert _setup(setup_token(), None, nombre=" Ana ", cedula=" 1234567 ").status_code == 200
    user = Membership.unscoped.get().user
    assert (user.full_name, user.professional_id) == ("Ana", "1234567")


def test_multi_mode_admin_may_skip_professional_id() -> None:
    assert _setup(setup_token(), None, modo="multi", cedula="").status_code == 200
    assert Membership.unscoped.get().user.professional_id == ""


def test_wizard_can_leave_second_factor_optional() -> None:
    assert _setup(setup_token(), requiere_2fa=False).status_code == 200
    assert Organization.objects.get().require_2fa is False
    assert AuditEvent.objects.get(action="org.alta").data["segundo_factor"] is False


def test_init_command(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    call_command("monali_init", "--token")
    out = capsys.readouterr().out
    assert setup_token() in out
    assert "/bienvenida" in out  # la pantalla del asistente; /setup es solo la API
    with pytest.raises(CommandError, match="--organizacion"):
        call_command("monali_init")
    monkeypatch.setenv("MONALI_INIT_PASSWORD", "123")
    with pytest.raises(CommandError):
        call_command("monali_init", "--organizacion", "C", "--email", "a@ejemplo.mx")
    monkeypatch.setenv("MONALI_INIT_PASSWORD", PASSWORD)
    call_command("monali_init", "--organizacion", "C", "--email", "a@ejemplo.mx")
    assert Organization.objects.count() == 1
    out = capsys.readouterr().out
    assert "a@ejemplo.mx" in out
    assert "Llave de recuperación" in out
    assert PASSWORD not in out
    # Se guarda el hash de la llave de acceso derivada, no de la contraseña.
    assert not UserKeys.objects.get(user__email="a@ejemplo.mx").user.check_password(PASSWORD)
    call_command("monali_init", "--token")
    assert capsys.readouterr().out == ""
    with pytest.raises(CommandError, match="solo se hace una vez"):
        call_command("monali_init", "--organizacion", "C", "--email", "b@ejemplo.mx")


def test_init_command_asks_password_twice(monkeypatch: pytest.MonkeyPatch) -> None:
    answers = iter([PASSWORD, "distinta"])
    monkeypatch.setattr("getpass.getpass", lambda prompt: next(answers))
    with pytest.raises(CommandError, match="no coinciden"):
        call_command("monali_init", "--organizacion", "C", "--email", "a@ejemplo.mx")
    answers = iter([PASSWORD, PASSWORD])
    call_command("monali_init", "--organizacion", "C", "--email", "a@ejemplo.mx")
    assert Organization.objects.exists()


def test_country_pack_follows_the_organization(settings: Any) -> None:
    from apps.core_country import get_country_pack

    settings.COUNTRY = "zz"  # solo es el valor por defecto del asistente
    Organization.objects.create(name="C", country="mx")
    assert get_country_pack().code == "mx"
