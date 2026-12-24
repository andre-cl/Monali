import time
from collections.abc import Callable
from datetime import timedelta
from types import SimpleNamespace
from typing import Any
from unittest import mock

import pytest
from django.test import Client
from django.utils import timezone
from django_otp.oath import TOTP
from webauthn.helpers import bytes_to_base64url
from webauthn.helpers.exceptions import InvalidAuthenticationResponse

from apps.accounts.models import BackupCodeDevice, TOTPDevice, User, WebAuthnDevice
from apps.accounts.otp import VERIFIED_AT
from apps.audit.models import AuditEvent
from apps.orgs.models import Membership, Organization, Role
from tests.conftest import PASSWORD, post


@pytest.fixture
def org(make_org: Callable[..., Organization]) -> Organization:
    return make_org()


@pytest.fixture
def user(org: Organization, make_member: Callable[..., User]) -> User:
    return make_member(org)


def _login(user: User) -> Client:
    client = Client()
    assert post(client, "/api/auth/login", {"email": user.email, "password": PASSWORD}).status_code == 200
    return client


def _totp_code(device: TOTPDevice, offset: int = 0) -> str:
    totp = TOTP(device.bin_key, device.step, device.t0, device.digits, device.drift)
    totp.time = time.time() + offset
    return f"{totp.token():06d}"


def _require(user: User) -> None:
    user.require_2fa = True
    user.save(update_fields=["require_2fa"])


def _enroll_totp(user: User) -> TOTPDevice:
    client = _login(user)
    assert post(client, "/api/auth/2fa/totp").json()["uri"].startswith("otpauth://totp/Monali")
    device: TOTPDevice = TOTPDevice.objects.get(user=user)
    # El secreto se guarda cifrado con la llave maestra del servidor, nunca en claro.
    assert device.bin_key.hex().encode() not in bytes(device.key_env)
    assert device.bin_key not in bytes(device.key_env)
    assert post(client, "/api/auth/2fa/totp/confirmar", {"codigo": "000000x"}).status_code == 400
    device.refresh_from_db()
    device.throttle_reset()  # el fallo anterior activa la espera exponencial
    response = post(client, "/api/auth/2fa/totp/confirmar", {"codigo": _totp_code(device)})
    assert response.status_code == 200
    assert client.get("/api/org").status_code == 200
    return device


def test_totp_flow(user: User) -> None:
    device = _enroll_totp(user)
    _require(user)
    client = _login(user)
    assert client.get("/api/auth/me").json()["requiere_2fa"] is True
    denied = client.get("/api/org")
    assert denied.status_code == 403
    assert denied.json()["code"] == "2fa_requerida"
    assert post(client, "/api/auth/2fa/verificar", {"codigo": "123"}).status_code == 400
    assert AuditEvent.objects.filter(action="auth.2fa_fallido", actor_id=user.pk).exists()
    device.refresh_from_db()
    device.throttle_reset()
    assert post(client, "/api/auth/2fa/verificar", {"codigo": _totp_code(device, 30)}).status_code == 200
    assert client.get("/api/org").status_code == 200


def test_password_alone_cannot_add_a_new_factor(user: User) -> None:
    _enroll_totp(user)
    _require(user)
    client = _login(user)
    for url in ["/api/auth/2fa/totp", "/api/auth/2fa/respaldo", "/api/auth/2fa/passkey/registro/opciones"]:
        response = post(client, url)
        assert response.status_code == 403, url
        assert response.json()["code"] == "2fa_requerida"


def test_backup_codes_are_single_use_and_hashed(user: User) -> None:
    client = _login(user)
    codes = post(client, "/api/auth/2fa/respaldo").json()["codigos"]
    assert len(codes) == 10
    device = BackupCodeDevice.objects.get(user=user)
    assert codes[0] not in str(device.code_hashes)
    _require(user)

    client = _login(user)
    assert post(client, "/api/auth/2fa/verificar", {"codigo": codes[0]}).status_code == 200
    assert client.get("/api/org").status_code == 200

    client = _login(user)
    assert post(client, "/api/auth/2fa/verificar", {"codigo": codes[0]}).status_code == 400


def test_backup_codes_are_throttled(user: User) -> None:
    client = _login(user)
    codes = post(client, "/api/auth/2fa/respaldo").json()["codigos"]
    _require(user)
    client = _login(user)
    post(client, "/api/auth/2fa/verificar", {"codigo": "malo"})
    # Tras un fallo hay espera exponencial: ni el código correcto pasa de inmediato.
    assert post(client, "/api/auth/2fa/verificar", {"codigo": codes[1]}).status_code == 400


def test_factor_is_not_asked_while_switch_is_off(user: User) -> None:
    _enroll_totp(user)
    client = _login(user)
    me = client.get("/api/auth/me").json()
    assert me["requiere_2fa"] is False
    assert me["segundo_factor_activo"] is False
    assert client.get("/api/org").status_code == 200


def test_switch_needs_a_factor_and_is_audited(user: User) -> None:
    client = _login(user)
    response = post(client, "/api/auth/2fa/activar", {"activo": True})
    assert response.status_code == 400
    assert response.json()["code"] == "sin_factor"

    post(client, "/api/auth/2fa/respaldo")
    assert post(client, "/api/auth/2fa/activar", {"activo": True}).json()["segundo_factor_activo"] is True
    assert AuditEvent.objects.filter(action="auth.2fa_activado", actor_id=user.pk).exists()

    client = _login(user)
    assert client.get("/api/auth/me").json()["requiere_2fa"] is True
    # Con el interruptor encendido, la contraseña sola no basta para apagarlo.
    assert post(client, "/api/auth/2fa/activar", {"activo": False}).json()["code"] == "2fa_requerida"


def test_switch_off_is_audited(user: User) -> None:
    client = _login(user)
    post(client, "/api/auth/2fa/respaldo")
    post(client, "/api/auth/2fa/activar", {"activo": True})
    assert post(client, "/api/auth/2fa/activar", {"activo": False}).json()["segundo_factor_activo"] is False
    assert AuditEvent.objects.filter(action="auth.2fa_desactivado", actor_id=user.pk).exists()
    assert _login(user).get("/api/auth/me").json()["requiere_2fa"] is False


def test_org_can_require_2fa(org: Organization, user: User) -> None:
    org.require_2fa = True
    org.save()
    client = _login(user)
    me = client.get("/api/auth/me").json()
    assert me["requiere_2fa"] is True
    assert me["puede_inscribir_2fa"] is True
    assert client.get("/api/org").json()["code"] == "2fa_requerida"
    post(client, "/api/auth/2fa/respaldo")  # inscribirse verifica la sesión
    assert client.get("/api/org").status_code == 200


def test_removing_the_last_factor_turns_the_switch_off(user: User) -> None:
    client = _login(user)
    post(client, "/api/auth/2fa/respaldo")
    post(client, "/api/auth/2fa/activar", {"activo": True})
    device_id = client.get("/api/auth/me").json()["factores"][0]["id"]
    me = post(client, "/api/auth/2fa/quitar", {"id": device_id})
    assert me.status_code == 200
    user.refresh_from_db()
    assert user.require_2fa is False


def test_remove_device(user: User) -> None:
    client = _login(user)
    post(client, "/api/auth/2fa/respaldo")
    device_id = client.get("/api/auth/me").json()["factores"][0]["id"]
    assert post(client, "/api/auth/2fa/quitar", {"id": "accounts.totpdevice/999"}).status_code == 404
    assert post(client, "/api/auth/2fa/quitar", {"id": device_id}).status_code == 200
    assert not BackupCodeDevice.objects.exists()


def _fake_credential(raw_id: bytes) -> dict[str, Any]:
    return {"id": bytes_to_base64url(raw_id), "rawId": bytes_to_base64url(raw_id), "response": {}}


def test_passkey_register_and_authenticate(user: User) -> None:
    client = _login(user)
    assert post(client, "/api/auth/2fa/passkey/registro", {"credential": {}}).json()["code"] == "reto"
    options = post(client, "/api/auth/2fa/passkey/registro/opciones").json()
    assert options["rp"]["id"] == "testserver"
    registered = SimpleNamespace(credential_id=b"cred-1", credential_public_key=b"pk", sign_count=0)
    with mock.patch("apps.accounts.api.verify_registration_response", return_value=registered) as verify:
        response = post(client, "/api/auth/2fa/passkey/registro", {"credential": {}, "nombre": "Llave"})
    assert response.status_code == 200
    assert verify.call_args.kwargs["expected_origin"] == "http://testserver"
    assert WebAuthnDevice.objects.get(user=user).name == "Llave"
    _require(user)

    client = _login(user)
    assert client.get("/api/auth/me").json()["requiere_2fa"] is True
    options = post(client, "/api/auth/2fa/passkey/opciones").json()
    assert options["allowCredentials"][0]["id"] == bytes_to_base64url(b"cred-1")

    path = "apps.accounts.api.verify_authentication_response"
    with mock.patch(path, return_value=SimpleNamespace(new_sign_count=5)):
        unknown = post(client, "/api/auth/2fa/passkey", {"credential": _fake_credential(b"otra")})
    assert unknown.status_code == 400

    post(client, "/api/auth/2fa/passkey/opciones")
    with mock.patch(path, side_effect=InvalidAuthenticationResponse("firma")):
        bad = post(client, "/api/auth/2fa/passkey", {"credential": _fake_credential(b"cred-1")})
    assert bad.status_code == 400

    post(client, "/api/auth/2fa/passkey/opciones")
    with mock.patch(path, return_value=SimpleNamespace(new_sign_count=5)):
        ok = post(client, "/api/auth/2fa/passkey", {"credential": _fake_credential(b"cred-1")})
    assert ok.status_code == 200
    assert WebAuthnDevice.objects.get(user=user).sign_count == 5
    assert client.get("/api/org").status_code == 200


def test_invalid_passkey_registration_is_rejected(user: User) -> None:
    from webauthn.helpers.exceptions import InvalidRegistrationResponse

    client = _login(user)
    post(client, "/api/auth/2fa/passkey/registro/opciones")
    with mock.patch(
        "apps.accounts.api.verify_registration_response", side_effect=InvalidRegistrationResponse("x")
    ):
        response = post(client, "/api/auth/2fa/passkey/registro", {"credential": {}})
    assert response.status_code == 400
    assert not WebAuthnDevice.objects.exists()


def _verified_minutes_ago(client: Client, minutes: int) -> None:
    session = client.session
    session[VERIFIED_AT] = (timezone.now() - timedelta(minutes=minutes)).isoformat()
    session.save()


def test_removing_a_factor_needs_a_fresh_verification(user: User) -> None:
    """ASVS B-07 (V7.5.1): con una sesión robada no se puede quitar el factor de la víctima."""
    device = _enroll_totp(user)
    client = _login(user)
    device_id = client.get("/api/auth/me").json()["factores"][0]["id"]
    assert post(client, "/api/auth/2fa/quitar", {"id": device_id}).json()["code"] == "reautenticar"
    post(client, "/api/auth/2fa/verificar", {"codigo": _totp_code(device)})
    _verified_minutes_ago(client, 6)
    response = post(client, "/api/auth/2fa/quitar", {"id": device_id})
    assert (response.status_code, response.json()["code"]) == (403, "reautenticar")
    assert TOTPDevice.objects.filter(user=user).exists()
    _verified_minutes_ago(client, 4)
    assert post(client, "/api/auth/2fa/quitar", {"id": device_id}).status_code == 200


def test_turning_2fa_off_needs_a_fresh_verification(user: User) -> None:
    client = _login(user)
    post(client, "/api/auth/2fa/respaldo")
    assert post(client, "/api/auth/2fa/activar", {"activo": True}).status_code == 200
    _verified_minutes_ago(client, 6)
    # Encenderlo no la pide: solo sube la protección.
    assert post(client, "/api/auth/2fa/activar", {"activo": True}).status_code == 200
    assert post(client, "/api/auth/2fa/activar", {"activo": False}).json()["code"] == "reautenticar"
    user.refresh_from_db()
    assert user.require_2fa is True


def test_admin_resets_the_factors_of_someone_who_lost_them(
    org: Organization, user: User, make_member: Any
) -> None:
    """ASVS B-18 (V6.4.4): quien pierde celular y códigos no queda fuera para siempre."""
    therapist = make_member(org, Role.TERAPEUTA)
    _enroll_totp(therapist)
    post(_login(therapist), "/api/auth/2fa/respaldo")
    _require(therapist)
    theirs = _login(therapist)
    admin = _login(user)
    member = Membership.unscoped.get(user=therapist)
    url = f"/api/org/miembros/{member.pk}/reiniciar-factores"

    assert post(theirs, url).status_code == 403  # solo quien administra miembros
    assert post(admin, url).status_code == 200
    assert not TOTPDevice.objects.filter(user=therapist).exists()
    assert not BackupCodeDevice.objects.filter(user=therapist).exists()
    therapist.refresh_from_db()
    assert therapist.require_2fa is False
    assert theirs.get("/api/auth/me").status_code == 401  # quien tenga su sesión, fuera
    assert AuditEvent.objects.get(action="miembros.factores_reiniciados").data == {"usuario": therapist.pk}
    # Al volver a entrar puede inscribir uno nuevo.
    assert _login(therapist).get("/api/auth/me").json()["puede_inscribir_2fa"] is True

    mine = Membership.unscoped.get(user=user)
    assert post(admin, f"/api/org/miembros/{mine.pk}/reiniciar-factores").status_code == 409
    assert post(admin, "/api/org/miembros/999999/reiniciar-factores").status_code == 404
