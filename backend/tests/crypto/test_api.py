"""Flujos completos por API, haciendo en Python lo que hará el navegador (apps.crypto.keys)."""

from typing import Any

import nacl.utils
import pytest
from django.conf import settings
from django.test import Client
from nacl.public import PrivateKey

from apps.audit.models import AuditEvent
from apps.crypto import envelope as env
from apps.crypto import keys, services, signing
from apps.crypto.models import OrgKey, OrgKeyGrant, RecordKey, UserKeys
from apps.orgs.models import Membership, Organization
from apps.orgs.scope import activate
from apps.orgs.services import setup_token
from tests.conftest import PASSWORD, make_bundle, post
from tests.crypto_helpers import server_record

pytestmark = pytest.mark.django_db
EMAIL = "admin@ejemplo.mx"


class Browser:
    """El navegador: deriva llaves de la contraseña y nunca la manda al servidor."""

    def __init__(self) -> None:
        self.http = Client()
        self.private = b""
        self.public = b""

    def login(self, email: str, password: str) -> Any:
        params = self.http.get(f"/api/auth/kdf?email={email}").json()
        master = keys.derive_master(password, keys.b64d(params["salt"]), params["ops"], params["mem"])
        response = post(self.http, "/api/auth/login", {"email": email, "password": keys.access_key(master)})
        if response.status_code == 200:
            mine = self.http.get("/api/crypto/llaves").json()
            self.public = keys.b64d(mine["publica"])
            self.private = env.decrypt(
                keys.subkey(master, keys.WRAP), keys.b64d(mine["privada"]), keys.PRIVATE_KEY_CONTEXT
            )
        return response

    def org_key(self) -> bytes:
        grant = self.http.get("/api/crypto/llaves").json()["organizacion"]
        return env.open_sealed(self.public, self.private, keys.b64d(grant["sobre"]))


@pytest.fixture
def recovery() -> str:
    """Instalación nueva por el asistente web; devuelve la llave de recuperación del admin."""
    bundle, recovery_text = make_bundle()
    body = {
        "token": setup_token(),
        "organizacion": "Demo",
        "email": EMAIL,
        "llaves": bundle,
        "nombre": "Mariana Sintética",
        "cedula": "1234567",
        "requiere_2fa": False,  # estas pruebas son de llaves; el segundo factor tiene las suyas
    }
    assert post(Client(), "/api/setup", body).status_code == 200
    return recovery_text


def test_kdf_does_not_reveal_who_has_an_account(recovery: str) -> None:
    client = Client()
    known = client.get(f"/api/auth/kdf?email={EMAIL.upper()}").json()
    assert known["salt"] == keys.b64e(bytes(UserKeys.objects.get().kdf_salt))
    fake = client.get("/api/auth/kdf?email=nadie@ejemplo.mx").json()
    assert fake == client.get("/api/auth/kdf?email=nadie@ejemplo.mx").json()  # estable
    assert fake.keys() == known.keys() and fake["salt"] != known["salt"]
    assert (fake["ops"], fake["mem"]) == (settings.KDF_OPSLIMIT, settings.KDF_MEMLIMIT)


def test_login_with_derived_key_and_open_the_org_key(recovery: str) -> None:
    browser = Browser()
    assert browser.login(EMAIL, "otra-contraseña").status_code == 401
    assert browser.login(EMAIL, PASSWORD).status_code == 200
    org = Organization.objects.get()
    assert browser.org_key() == services.org_key_for_server(org)
    # La contraseña no se manda: el servidor no la puede comprobar.
    assert post(Client(), "/api/auth/login", {"email": EMAIL, "password": PASSWORD}).status_code == 401


def test_my_keys_without_keys_is_404(make_org: Any, make_member: Any, login_as: Any) -> None:
    assert login_as(make_member(make_org())).get("/api/crypto/llaves").status_code == 404


def _recover(recovery_text: str, new_password: str, *, answer: bytes | None = None, **override: Any) -> Any:
    """El navegador con el kit: paso 1, abre su privada y el reto; paso 2, paquete nuevo."""
    client = Client()
    recovery_key = keys.decode_recovery(recovery_text)
    verifier = keys.recovery_verifier(recovery_key)
    start = post(client, "/api/auth/recuperar/inicio", {"email": EMAIL, "verificador": verifier})
    if start.status_code != 200:
        return start
    private = env.decrypt(recovery_key, keys.b64d(start.json()["recuperacion"]), keys.PRIVATE_KEY_CONTEXT)
    public = bytes(PrivateKey(private).public_key)
    challenge = env.open_sealed(public, private, keys.b64d(start.json()["reto"]))
    salt = bytes(16)
    master = keys.derive_master(new_password, salt, settings.KDF_OPSLIMIT, settings.KDF_MEMLIMIT)
    new_recovery = keys.random_key()
    bundle = {
        "kdf": {"salt": keys.b64e(salt), "ops": settings.KDF_OPSLIMIT, "mem": settings.KDF_MEMLIMIT},
        "acceso": keys.access_key(master),
        "publica": keys.b64e(public),
        "privada": keys.b64e(
            env.encrypt(keys.subkey(master, keys.WRAP), "wrap", private, keys.PRIVATE_KEY_CONTEXT)
        ),
        "recuperacion": keys.b64e(env.encrypt(new_recovery, "recovery", private, keys.PRIVATE_KEY_CONTEXT)),
        "verificador_recuperacion": keys.recovery_verifier(new_recovery),
        **keys.sign_bundle(private),  # la misma privada da la misma llave de firma
    }
    body = {
        "email": EMAIL,
        "verificador": verifier,
        "reto": keys.b64e(challenge if answer is None else answer),
        "llaves": bundle,
        **override,
    }
    return post(client, "/api/auth/recuperar", body)


def test_recovery_kit_restores_access(recovery: str) -> None:
    old_session = Browser()
    old_session.login(EMAIL, PASSWORD)
    assert _recover(recovery, "nueva-contraseña-larga-9").status_code == 200
    assert old_session.http.get("/api/auth/me").status_code == 401  # sesiones anteriores cerradas
    assert Browser().login(EMAIL, PASSWORD).status_code == 401
    browser = Browser()
    assert browser.login(EMAIL, "nueva-contraseña-larga-9").status_code == 200
    assert browser.org_key() == services.org_key_for_server(Organization.objects.get())
    assert AuditEvent.objects.filter(action="auth.recuperacion").exists()
    # El kit usado ya no sirve: el paquete nuevo trae otra llave de recuperación.
    assert _recover(recovery, "otra-mas-larga-123").status_code == 401


def test_recovery_rejects_wrong_kit_other_keypair_and_bad_bundle(recovery: str) -> None:
    wrong = keys.encode_recovery(keys.random_key())
    assert _recover(wrong, "x").json()["code"] == "recuperacion"
    assert AuditEvent.objects.filter(action="auth.login_fallido").exists()
    other_public = keys.b64e(keys.new_keypair()[0])
    response = _recover(recovery, "x", llaves={**make_bundle()[0], "publica": other_public})
    assert response.json()["code"] == "llaves"
    public = keys.b64e(bytes(UserKeys.objects.get().public_key))
    response = _recover(recovery, "x", llaves={**make_bundle()[0], "publica": public, "privada": "AAAA"})
    assert response.json()["code"] == "llaves"
    # Reusar la misma llave de recuperación no se permite: el kit usado debe dejar de servir.
    same_kit = {**make_bundle()[0], "publica": public}
    same_kit["verificador_recuperacion"] = keys.recovery_verifier(keys.decode_recovery(recovery))
    assert _recover(recovery, "x", llaves=same_kit).json()["code"] == "llaves"


def test_a_leaked_verifier_alone_cannot_replace_the_keys(recovery: str) -> None:
    """H3: quien solo vio el verificador (logs, proxy) no abre el reto y no cambia nada."""
    before = UserKeys.objects.get()
    response = _recover(recovery, "atacante-larga-123", answer=b"no-se-abrir-el-reto")
    assert response.json()["code"] == "recuperacion"
    after = UserKeys.objects.get()
    assert bytes(after.private_key_env) == bytes(before.private_key_env)
    assert Browser().login(EMAIL, PASSWORD).status_code == 200
    unknown = post(
        Client(), "/api/auth/recuperar/inicio", {"email": "nadie@ejemplo.mx", "verificador": "00" * 32}
    )
    assert unknown.json()["code"] == "recuperacion"
    # Sin paso 1 tampoco.
    body = {"email": EMAIL, "verificador": "00" * 32, "reto": "AAAA", "llaves": {}}
    assert post(Client(), "/api/auth/recuperar", body).status_code == 401


def test_the_challenge_expires(recovery: str, monkeypatch: pytest.MonkeyPatch) -> None:
    import apps.accounts.api as accounts_api

    monkeypatch.setattr(accounts_api, "RECOVERY_SECONDS", -1)
    assert _recover(recovery, "nueva-contraseña-larga-9").json()["code"] == "recuperacion"


def test_recovery_attempts_are_locked_out(recovery: str) -> None:
    wrong = keys.encode_recovery(keys.random_key())
    for _ in range(settings.AXES_FAILURE_LIMIT):
        _recover(wrong, "x")
    response = _recover(recovery, "nueva-contraseña-larga-9")  # el kit correcto, pero bloqueado
    assert (response.status_code, response.json()["code"]) == (429, "bloqueado")


def _new_password_body(browser: Browser, current: str, new: str, **override: Any) -> dict[str, Any]:
    """Lo que hace el navegador al cambiar la contraseña: misma privada, envuelta con la nueva."""
    params = browser.http.get(f"/api/auth/kdf?email={EMAIL}").json()
    old_master = keys.derive_master(current, keys.b64d(params["salt"]), params["ops"], params["mem"])
    fresh = browser.http.get("/api/auth/kdf/nuevo").json()
    salt = nacl.utils.random(keys.SALT_BYTES)
    master = keys.derive_master(new, salt, fresh["ops"], fresh["mem"])
    wrapped = env.encrypt(keys.subkey(master, keys.WRAP), "wrap", browser.private, keys.PRIVATE_KEY_CONTEXT)
    bundle = {
        "kdf": {"salt": keys.b64e(salt), **fresh},
        "acceso": keys.access_key(master),
        "privada": keys.b64e(wrapped),
    }
    return {"actual": keys.access_key(old_master), "llaves": {**bundle, **override}}


def test_change_password_keeps_the_keys_and_closes_other_sessions(recovery: str) -> None:
    """ASVS B-01 (V6.2.2, V6.2.3): cambiar la contraseña con la actual, sin el kit."""
    other = _admin()
    browser = _admin()
    before = UserKeys.objects.get()
    body = _new_password_body(browser, PASSWORD, "nueva-contraseña-larga-9")
    assert post(browser.http, "/api/auth/contrasena", body).status_code == 200
    assert browser.http.get("/api/auth/me").status_code == 200  # esta sesión sigue
    assert other.http.get("/api/auth/me").status_code == 401  # las demás se cierran
    after = UserKeys.objects.get()
    assert bytes(after.public_key) == bytes(before.public_key)
    assert bytes(after.recovery_env) == bytes(before.recovery_env)  # el kit sigue sirviendo
    assert Browser().login(EMAIL, PASSWORD).status_code == 401
    again = Browser()
    assert again.login(EMAIL, "nueva-contraseña-larga-9").status_code == 200
    assert again.private == browser.private
    assert AuditEvent.objects.filter(action="auth.contrasena").exists()
    assert _recover(recovery, "otra-mas-larga-123").status_code == 200


def test_change_password_needs_the_current_one_and_a_valid_bundle(recovery: str) -> None:
    browser = _admin()
    before = UserKeys.objects.get()
    wrong = _new_password_body(browser, "no-es-la-actual", "nueva-contraseña-larga-9")
    response = post(browser.http, "/api/auth/contrasena", wrong)
    assert (response.status_code, response.json()["code"]) == (400, "actual")
    assert AuditEvent.objects.filter(action="auth.login_fallido").exists()  # cuenta para el bloqueo
    for bad in (
        {"privada": keys.b64e(env.encrypt(keys.random_key(), "recovery", b"x" * 32))},
        {"kdf": {"salt": keys.b64e(b"s" * keys.SALT_BYTES), "ops": 1, "mem": 1}},
        {"acceso": "no-hex"},
        {"privada": None},
    ):
        body = _new_password_body(browser, PASSWORD, "nueva-contraseña-larga-9", **bad)
        assert post(browser.http, "/api/auth/contrasena", body).json()["code"] == "llaves"
    after = UserKeys.objects.get()
    assert bytes(after.private_key_env) == bytes(before.private_key_env)  # nada a medias
    assert Browser().login(EMAIL, PASSWORD).status_code == 200
    assert post(Client(), "/api/auth/contrasena", {"actual": "x", "llaves": {}}).status_code == 401


def test_change_password_attempts_are_locked_out(recovery: str) -> None:
    browser = _admin()
    wrong = _new_password_body(browser, "no-es-la-actual", "nueva-contraseña-larga-9")
    for _ in range(settings.AXES_FAILURE_LIMIT):
        post(browser.http, "/api/auth/contrasena", wrong)
    right = _new_password_body(browser, PASSWORD, "nueva-contraseña-larga-9")
    assert post(browser.http, "/api/auth/contrasena", right).status_code == 429


def _admin() -> Browser:
    browser = Browser()
    assert browser.login(EMAIL, PASSWORD).status_code == 200
    return browser


def _rotation(admin: Browser) -> dict[str, Any]:
    """Rotación preparada en el navegador a partir de GET /api/crypto/org."""
    state = admin.http.get("/api/crypto/org").json()
    old, new = admin.org_key(), keys.random_key()
    key_id = services.new_org_key_id(Organization.objects.get())
    rewraps = {}
    for record in state["expedientes"]:
        context = keys.record_context(record["key_id"])
        plain = env.decrypt(old, keys.b64d(record["copia"]), context)
        rewraps[str(record["id"])] = keys.b64e(env.encrypt(new, key_id, plain, context))
    sealed = {m["usuario"]: env.seal(keys.b64d(m["publica"]), key_id, new) for m in state["miembros"]}
    grants = {str(user): keys.b64e(data) for user, data in sealed.items()}
    # Cada entrega va firmada por el navegador de quien rota (6c): en E2E es obligatorio.
    signatures = {
        str(user): keys.b64e(signing.sign(admin.private, signing.grant_message(key_id, user, data)))
        for user, data in sealed.items()
    }
    return {"key_id": key_id, "entregas": grants, "expedientes": rewraps, "firmas": signatures}


def test_standard_rotation_by_the_server(recovery: str) -> None:
    admin = _admin()
    before = admin.org_key()
    response = post(admin.http, "/api/crypto/org/rotar")
    assert response.status_code == 200
    assert response.json()["key_id"] == OrgKey.unscoped.get().key_id
    assert admin.org_key() != before


def test_switch_to_e2e_and_rotate_from_the_browser(recovery: str) -> None:
    admin = _admin()
    org = Organization.objects.get()
    with activate(org.pk):
        record = server_record(org)
    bad = {**_rotation(admin), "expedientes": {}}
    assert post(admin.http, "/api/crypto/org/e2e", bad).json()["code"] == "llaves"
    unsigned = {**_rotation(admin), "firmas": {}}
    assert post(admin.http, "/api/crypto/org/e2e", unsigned).json()["code"] == "llaves"  # sin firma, no
    assert post(admin.http, "/api/crypto/org/e2e", _rotation(admin)).json() == {"modo": "e2e"}
    grant = OrgKeyGrant.unscoped.get()
    assert grant.signed_by_id is not None and grant.signature
    mine = admin.http.get("/api/crypto/llaves").json()["organizacion"]
    signer = keys.b64d(mine["firmante_publica"])
    assert signer == signing.sign_public(admin.private)
    message = signing.grant_message(mine["key_id"], grant.user_id, keys.b64d(mine["sobre"]))
    assert signing.verify(signer, message, keys.b64d(mine["firma"]))
    assert OrgKey.unscoped.get().server_env is None
    assert post(admin.http, "/api/crypto/org/e2e", _rotation(admin)).status_code == 400  # ya es E2E
    # En E2E el servidor ya no rota solo: hace falta el navegador.
    assert post(admin.http, "/api/crypto/org/rotar").json()["code"] == "llaves"
    assert post(admin.http, "/api/crypto/org/rotar", {**_rotation(admin), "entregas": {}}).status_code == 400
    assert post(admin.http, "/api/crypto/org/rotar", _rotation(admin)).status_code == 200
    record.refresh_from_db()
    plain = env.decrypt(admin.org_key(), bytes(record.org_env), keys.record_context(record.key_id))
    assert len(plain) == 32
    assert RecordKey.unscoped.count() == 1


def test_e2e_grant_for_a_new_member(recovery: str, make_member: Any) -> None:
    admin = _admin()
    org = Organization.objects.get()
    post(admin.http, "/api/crypto/org/e2e", _rotation(admin))
    newcomer = make_member(org)
    bundle, _recovery = make_bundle()
    services.register_user_keys(newcomer, bundle)
    key_id = OrgKey.unscoped.get().key_id
    sealed = env.seal(keys.b64d(bundle["publica"]), key_id, admin.org_key())
    url = "/api/crypto/org/entrega"
    not_member = {"usuario": 999999, "sobre": keys.b64e(sealed), "firma": keys.b64e(b"x" * 64)}
    assert post(admin.http, url, not_member).status_code == 400
    wrong = env.seal(keys.b64d(bundle["publica"]), "org:otra", admin.org_key())
    assert post(admin.http, url, {"usuario": newcomer.pk, "sobre": keys.b64e(wrong)}).status_code == 400
    assert (
        post(admin.http, url, {"usuario": newcomer.pk, "sobre": keys.b64e(sealed)}).status_code == 400
    )  # sin firma
    signature = signing.sign(admin.private, signing.grant_message(key_id, newcomer.pk, sealed))
    body = {"usuario": newcomer.pk, "sobre": keys.b64e(sealed), "firma": keys.b64e(signature)}
    assert post(admin.http, url, body).status_code == 200
    assert OrgKeyGrant.unscoped.filter(user=newcomer).exists()
    assert Membership.unscoped.filter(user=newcomer).exists()


def test_e2e_org_from_the_wizard_gets_its_first_key_from_the_browser() -> None:
    bundle, _recovery = make_bundle()
    body = {
        "token": setup_token(),
        "organizacion": "Demo",
        "email": EMAIL,
        "llaves": bundle,
        "nombre": "Mariana Sintética",
        "cedula": "1234567",
        "cifrado": "e2e",
        "requiere_2fa": False,  # esta prueba es de llaves; el segundo factor tiene las suyas
    }
    assert post(Client(), "/api/setup", body).status_code == 200
    admin = _admin()
    assert admin.http.get("/api/crypto/llaves").json()["organizacion"] is None
    state = admin.http.get("/api/crypto/org").json()
    assert (state["llave_actual"], state["organizacion"]) == (None, Organization.objects.get().pk)
    key, key_id = keys.random_key(), f"org:{state['organizacion']}:{'ab' * 6}"
    sealed = {m["usuario"]: env.seal(keys.b64d(m["publica"]), key_id, key) for m in state["miembros"]}
    first = {
        "key_id": key_id,
        "entregas": {str(u): keys.b64e(d) for u, d in sealed.items()},
        "firmas": {
            str(u): keys.b64e(signing.sign(admin.private, signing.grant_message(key_id, u, d)))
            for u, d in sealed.items()
        },
        "expedientes": {},
    }
    assert post(admin.http, "/api/crypto/org/rotar", first).json() == {"key_id": key_id}
    assert admin.org_key() == key
    assert OrgKey.unscoped.get().server_env is None  # el servidor nunca la tuvo


def test_rewrap_rejects_incomplete_bundles_and_users_without_keys(recovery: str, make_member: Any) -> None:
    user = UserKeys.objects.get().user
    good = _new_password_body(_admin(), PASSWORD, "nueva-contraseña-larga-9")["llaves"]
    for broken in ({**good, "kdf": {}}, {k: v for k, v in good.items() if k != "acceso"}):
        with pytest.raises(services.InvalidBundleError, match="incompleto"):
            services.rewrap_private_key(user, broken)
    stranger = make_member(Organization.objects.get())  # sin UserKeys
    with pytest.raises(services.InvalidBundleError, match="sin_llaves"):
        services.rewrap_private_key(stranger, good)
