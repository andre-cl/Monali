"""Fase 8c: aplicación remota con link de un solo uso. El paciente no tiene sesión ni la llave del
expediente: cifra con sealed box a la pública del link, derivada de la llave del expediente."""

import uuid
from datetime import timedelta
from typing import Any

import pytest
from django.conf import settings
from django.core.cache import cache
from django.test import Client
from django.utils import timezone

from apps.assessments.models import RemoteLink, Result
from apps.audit.models import AuditEvent
from apps.crypto import envelope as env
from apps.crypto import keys, services
from apps.crypto.envelope import CryptoError
from apps.crypto.models import OrgKey, RecordKey
from apps.orgs.models import Membership, Organization, Role
from apps.orgs.services import hash_token
from apps.records import client
from apps.templates_engine.models import Template
from tests.conftest import database_contains
from tests.records.conftest import Clinician, org_key_id
from tests.records.test_api import _create

pytestmark = pytest.mark.django_db

CANARY = "CANARIO-5521"
CALM: dict[str, Any] = {
    "respuestas": {f"r{i}": 0 for i in range(1, 10)},
    "puntajes": {"total": {"puntaje": 0, "corte": 0}},
    "alertas": [],
}
RISK: dict[str, Any] = {**CALM, "respuestas": {**CALM["respuestas"], "r9": 2}, "alertas": ["r9"]}


@pytest.fixture(autouse=True)
def _fresh_throttle() -> None:
    cache.clear()  # el límite por IP vive en el caché, que no se reinicia entre pruebas


@pytest.fixture
def setup(org: Organization, clinician: Any, patient: Any) -> tuple[Clinician, uuid.UUID, bytes]:
    therapist = clinician()
    uid, key = _create(therapist, org, [patient()])
    return therapist, uid, key


def _latest(uid: uuid.UUID) -> str:
    latest = services.latest_record_key(uid)
    assert latest is not None
    return latest.key_id


def _new_link(who: Clinician, uid: uuid.UUID, key: bytes, test: str = "phq9", **extra: Any) -> Any:
    template = Template.objects.get(organization__isnull=True, key=test)
    link_uid = uuid.uuid4()
    public, _private = client.remote_keypair(key, link_uid)
    body = {"uid": str(link_uid), "prueba": template.pk, "key_id": _latest(uid)}
    body |= {"llave_publica": keys.b64e(public), **extra}
    return who.post(f"/api/expedientes/{uid}/pruebas/links", body)


def _token(who: Clinician, uid: uuid.UUID, key: bytes, **extra: Any) -> str:
    created = _new_link(who, uid, key, **extra)
    assert created.status_code == 200, created.content
    token: str = created.json()["token"]
    return token


def _answer(token: str, data: dict[str, Any], http: Client | None = None) -> Any:
    """Lo que hace el navegador del paciente: pide la prueba, califica, sella y manda."""
    http = http or Client()
    page = http.get(f"/api/p/{token}")
    if page.status_code != 200:
        return page
    info = page.json()
    result_uid = uuid.uuid4()
    record_uid = uuid.UUID(info["expediente"])
    body = client.seal_remote_result(
        keys.b64d(info["llave_publica"]), info["key_id"], record_uid, result_uid, data
    )
    return http.post(f"/api/p/{token}", body, content_type="application/json")


def test_token_has_128_bits_and_only_its_hash_is_stored(setup: Any) -> None:
    therapist, uid, key = setup
    created = _new_link(therapist, uid, key).json()
    assert len(keys.b64d(created["token"])) == 16
    assert created["url"].endswith(f"/p/{created['token']}")
    link = RemoteLink.unscoped.get()
    assert link.token_hash == hash_token(created["token"])
    assert database_contains(created["token"]) == []
    assert abs(link.expires_at - link.created_at - timedelta(days=7)) < timedelta(seconds=5)
    assert AuditEvent.objects.filter(action="pruebas.link_crear").count() == 1


def test_patient_answers_and_therapist_reads_it(setup: Any) -> None:
    therapist, uid, key = setup
    token = _token(therapist, uid, key, dias=3)
    pending = therapist.http.get(f"/api/expedientes/{uid}/pruebas/links").json()
    assert pending["activa"] is True
    assert [(p["clave"], p["version_prueba"]) for p in pending["links"]] == [("phq9", 1)]
    page = Client().get(f"/api/p/{token}").json()
    assert page["definicion"]["clave"] == "phq9" and page["expediente"] == str(uid)
    assert _answer(token, RISK).status_code == 200

    stored = Result.unscoped.get()
    assert (stored.origin, stored.has_alert, stored.author_id) == ("remota", True, therapist.user.pk)
    assert RemoteLink.unscoped.get().used_at is not None
    assert therapist.http.get(f"/api/expedientes/{uid}/pruebas/links").json()["links"] == []
    listed = therapist.http.get(f"/api/expedientes/{uid}/pruebas").json()
    assert [(r["origen"], r["con_alerta"]) for r in listed] == [("remota", True)]
    assert client.open_remote_result(key, uid, uuid.UUID(listed[0]["uid"]), listed[0]["sobre"]) == RISK
    assert AuditEvent.objects.filter(action="pruebas.remota").count() == 1


def test_remote_envelope_is_bound_to_its_result(setup: Any) -> None:
    therapist, uid, key = setup
    _answer(_token(therapist, uid, key), CALM)
    sobre = Result.unscoped.get().env
    with pytest.raises(CryptoError):  # otro uid de resultado: el contexto adentro no coincide
        client.open_remote_result(key, uid, uuid.uuid4(), keys.b64e(bytes(sobre)))


def test_used_expired_revoked_or_unknown_links_do_not_accept_answers(setup: Any) -> None:
    """Puerta de salida: un link usado o caducado no acepta respuestas."""
    therapist, uid, key = setup
    used = _token(therapist, uid, key)
    assert _answer(used, CALM).status_code == 200
    expired = _token(therapist, uid, key)
    RemoteLink.unscoped.filter(token_hash=hash_token(expired)).update(expires_at=timezone.now())
    revoked = _token(therapist, uid, key)
    link_uid = RemoteLink.unscoped.get(token_hash=hash_token(revoked)).uid
    assert (
        therapist.post(f"/api/expedientes/{uid}/pruebas/links/{link_uid}", method="delete").status_code == 200
    )
    assert AuditEvent.objects.filter(action="pruebas.link_revocar").count() == 1

    for token in (used, expired, revoked, "x" * 22):
        page = Client().get(f"/api/p/{token}")
        assert (page.status_code, page.json()["code"]) == (410, "link_no_disponible")
        body = {"uid": str(uuid.uuid4()), "sobre": "AQID", "con_alerta": False}
        late = Client().post(f"/api/p/{token}", body, content_type="application/json")
        assert late.status_code == 410
    assert Result.unscoped.count() == 1
    # Un link usado ya no se revoca: su resultado es parte del expediente.
    used_uid = RemoteLink.unscoped.get(token_hash=hash_token(used)).uid
    assert (
        therapist.post(f"/api/expedientes/{uid}/pruebas/links/{used_uid}", method="delete").status_code == 404
    )


def test_link_dies_when_the_record_key_rotates(setup: Any) -> None:
    therapist, uid, key = setup
    token = _token(therapist, uid, key)
    RecordKey.unscoped.filter(record_uid=uid).update(rotation_needed=True)
    assert Client().get(f"/api/p/{token}").status_code == 410


def test_only_sealed_envelopes_for_this_link(setup: Any) -> None:
    therapist, uid, key = setup
    token = _token(therapist, uid, key)
    info = Client().get(f"/api/p/{token}").json()
    aead = client.encrypt_result(
        key, info["key_id"], uid, uuid.uuid4(), CALM, template_id=1, template_version=1
    )
    other_public, _ = keys.new_keypair()
    wrong_key_id = client.seal_remote_result(other_public, "rec:otro:1:remota:x", uid, uuid.uuid4(), CALM)
    for body in ({**aead, "uid": str(uuid.uuid4())}, wrong_key_id):
        bad = Client().post(f"/api/p/{token}", body, content_type="application/json")
        assert (bad.status_code, bad.json()["code"]) == (400, "llaves")
    assert RemoteLink.unscoped.get().used_at is None


@pytest.mark.parametrize("where", ["org", "terapeuta"])
@pytest.mark.parametrize("switch", ["remota", "phq9"])
def test_switches_block_remote_links(setup: Any, org: Organization, where: str, switch: str) -> None:
    therapist, uid, key = setup
    token = _token(therapist, uid, key)
    if where == "org":
        Organization.objects.filter(pk=org.pk).update(pruebas_desactivadas=[switch])
    else:
        Membership.unscoped.filter(user=therapist.user).update(pruebas_desactivadas=[switch])
    assert _new_link(therapist, uid, key).json()["code"] == "desactivada"
    activa = therapist.http.get(f"/api/expedientes/{uid}/pruebas/links").json()["activa"]
    assert activa is (switch != "remota")
    assert Client().get(f"/api/p/{token}").status_code == 410  # el link ya enviado tampoco sirve
    assert _new_link(therapist, uid, key, test="gad7").status_code == (409 if switch == "remota" else 200)


@pytest.mark.parametrize("role", [Role.SUPERVISOR, Role.RECEPCIONISTA, Role.AUDITOR])
def test_roles_that_cannot_send_links(setup: Any, clinician: Any, role: str) -> None:
    therapist, uid, key = setup
    _token(therapist, uid, key)
    other = clinician(role)
    assert _new_link(other, uid, key).status_code == 403
    assert other.http.get(f"/api/expedientes/{uid}/pruebas/links").status_code == 403


def test_link_needs_the_current_record_key(setup: Any) -> None:
    therapist, uid, key = setup
    assert _new_link(therapist, uid, key, key_id="rec:otro:1").json()["code"] == "llave_vieja"
    assert _new_link(therapist, uid, key, dias=0).status_code == 422
    assert _new_link(therapist, uid, key, dias=31).status_code == 422


def test_server_never_sees_answers(setup: Any) -> None:
    therapist, uid, key = setup
    data = {**CALM, "respuestas": {**CALM["respuestas"], "nota": CANARY}}
    assert _answer(_token(therapist, uid, key), data).status_code == 200
    assert database_contains(CANARY) == []


def test_attempts_are_limited_per_ip(setup: Any) -> None:
    for _ in range(30):
        assert Client().get("/api/p/no-existe").status_code == 410
    assert Client().get("/api/p/no-existe").status_code == 429


def test_e2e_remote_envelope_does_not_open_with_any_server_key(
    org: Organization, clinician: Any, patient: Any
) -> None:
    """Puerta de salida: en E2E el sobre remoto no se abre con ninguna llave del servidor."""
    admin = clinician(Role.ADMIN)
    uid, _old = _create(admin, org, [patient()])
    key = _switch_to_e2e(admin, org, uid)
    token = _token(admin, uid, key)
    assert _answer(token, RISK).status_code == 200
    sobre = keys.b64e(bytes(Result.unscoped.get().env))
    result_uid = Result.unscoped.get().uid

    assert not OrgKey.unscoped.filter(server_env__isnull=False).exists()
    with pytest.raises(CryptoError) as exc:
        services.org_key_for_server(org)
    assert exc.value.code == "modo_e2e"
    # Lo único que el servidor tiene: su llave maestra y lo que se deriva de ella.
    server_secrets = [settings.MASTER_KEY, keys.subkey(settings.MASTER_KEY, "monali:server-sign:v1")]
    for secret in server_secrets:
        with pytest.raises(CryptoError):
            client.open_remote_result(secret, uid, result_uid, sobre)
    assert client.open_remote_result(key, uid, result_uid, sobre) == RISK  # el terapeuta sí


def _switch_to_e2e(admin: Clinician, org: Organization, uid: uuid.UUID) -> bytes:
    """Pasa la organización a E2E y sube la versión 2 de la llave del expediente (como el navegador)."""
    org_key, _ = admin.org_key()
    new, key_id = keys.random_key(), services.new_org_key_id(org)
    record = RecordKey.unscoped.get(record_uid=uid)
    context = keys.record_context(record.key_id)
    rewrap = env.encrypt(new, key_id, env.decrypt(org_key, bytes(record.org_env), context), context)
    services.switch_to_e2e(
        org, key_id=key_id, grants={admin.user.pk: env.seal(admin.public, key_id, new)},
        record_rewraps={record.pk: rewrap},
    )  # fmt: skip
    record_key = keys.random_key()
    body = client.new_record(
        record_key,
        {admin.user.pk: admin.public},
        org_key=new,
        org_key_id=org_key_id(org),
        record_uid=uid,
        version=2,
        signer_private=admin.private,
    )
    assert admin.post(f"/api/expedientes/{uid}/llave", body).status_code == 200
    return record_key


# --- Link alcanzable desde fuera de la red (MONALI_URL_PUBLICA) ---

PUBLIC = "https://pruebas.ejemplo.mx"


def test_link_uses_the_public_url_when_configured(setup: Any, settings: Any) -> None:
    therapist, uid, key = setup
    settings.PUBLIC_URL = PUBLIC
    created = _new_link(therapist, uid, key).json()
    assert created["url"] == f"{PUBLIC}/p/{created['token']}"
    assert created["solo_red_local"] is False


def test_link_without_public_url_warns_it_is_local(setup: Any) -> None:
    therapist, uid, key = setup
    created = _new_link(therapist, uid, key).json()  # host "testserver": sin punto, no es público
    assert created["solo_red_local"] is True


@pytest.mark.parametrize(
    ("url", "local"),
    [
        ("http://192.168.1.10/p/x", True),
        ("http://10.0.0.2:8000/p/x", True),
        ("http://127.0.0.1/p/x", True),
        ("https://100.100.1.1/p/x", True),  # Tailscale (100.64/10)
        ("http://[fd00::1]/p/x", True),
        ("http://localhost:5173/p/x", True),
        ("https://consultorio.local/p/x", True),
        ("https://monali.home.arpa/p/x", True),
        ("https://pruebas.ejemplo.mx/p/x", False),
        ("http://8.8.8.8/p/x", False),
    ],
)
def test_only_local(url: str, local: bool) -> None:
    from apps.assessments.api import only_local

    assert only_local(url) is local


@pytest.fixture
def public_host(settings: Any) -> Client:
    settings.PUBLIC_URL, settings.PUBLIC_HOST = PUBLIC, "pruebas.ejemplo.mx"
    settings.ALLOWED_HOSTS = ["testserver", "pruebas.ejemplo.mx"]
    return Client(HTTP_HOST="pruebas.ejemplo.mx")


@pytest.mark.parametrize(
    "path", ["/api/pacientes", "/api/auth/sesion", "/entrar", "/", "/bitacora", "/health"]
)
def test_public_host_only_serves_the_patient_page(public_host: Client, path: str) -> None:
    assert public_host.get(path).status_code == 404


@pytest.mark.parametrize("path", ["/p/abc", "/api/auth/csrf"])
def test_public_host_lets_the_patient_page_through(public_host: Client, path: str) -> None:
    assert public_host.get(path).status_code == 200  # /api/p/<token> lo cubre la prueba siguiente


def test_patient_answers_through_the_public_host(setup: Any, public_host: Client) -> None:
    therapist, uid, key = setup
    assert _answer(_token(therapist, uid, key), CALM, public_host).status_code == 200


def test_local_host_is_untouched_by_the_public_url(setup: Any, settings: Any) -> None:
    therapist, _uid, _key = setup
    settings.PUBLIC_URL, settings.PUBLIC_HOST = PUBLIC, "pruebas.ejemplo.mx"
    assert therapist.http.get("/api/pacientes").status_code == 200
