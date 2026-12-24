"""Fase 9c: consentimiento por link de un solo uso. Es un RemoteLink de la 8c cuya
plantilla es de consentimiento: el paciente escribe su nombre, ve el texto exacto, acepta y sella
{texto, nombre, trazo} a la pública del link. El hash del texto va en claro."""

import hashlib
import uuid
from typing import Any

import pytest
from django.conf import settings
from django.core.cache import cache
from django.test import Client
from django.utils import timezone

from apps.assessments.models import RemoteLink
from apps.assessments.services import check_switches
from apps.audit.models import AuditEvent
from apps.crypto import keys
from apps.crypto.envelope import CryptoError
from apps.orgs.models import Membership, Organization, Role
from apps.orgs.services import hash_token
from apps.records import client
from apps.records.models import Consent
from apps.templates_engine.models import Template
from tests.assessments.test_remote import _latest, _switch_to_e2e, public_host
from tests.assessments.test_remote import _token as _test_token
from tests.conftest import database_contains
from tests.records.conftest import Clinician
from tests.records.test_api import _create

__all__ = ["public_host"]

pytestmark = pytest.mark.django_db

CANARY = "CANARIO-9c07"


@pytest.fixture(autouse=True)
def _fresh_throttle() -> None:
    cache.clear()


@pytest.fixture
def setup(org: Organization, clinician: Any, patient: Any) -> tuple[Clinician, uuid.UUID, bytes]:
    therapist = clinician()
    uid, key = _create(therapist, org, [patient()])
    return therapist, uid, key


def _version(key: str = "tratamiento_mx") -> Any:
    return Template.objects.get(organization__isnull=True, key=key).versions.order_by("-version").first()


def _new_link(who: Clinician, uid: uuid.UUID, key: bytes, **extra: Any) -> Any:
    link_uid = uuid.uuid4()
    public, _private = client.remote_keypair(key, link_uid)
    body = {"uid": str(link_uid), "plantilla_version": _version().pk, "key_id": _latest(uid)}
    body |= {"llave_publica": keys.b64e(public), **extra}
    return who.post(f"/api/expedientes/{uid}/consentimientos/links", body)


def _token(who: Clinician, uid: uuid.UUID, key: bytes, **extra: Any) -> str:
    created = _new_link(who, uid, key, **extra)
    assert created.status_code == 200, created.content
    token: str = created.json()["token"]
    return token


def _sign(token: str, name: str = "Ana Prueba", http: Client | None = None) -> Any:
    """Lo que hace el navegador del paciente: llena el texto con su nombre, sella y manda el hash."""
    http = http or Client(HTTP_USER_AGENT="Navegador/1.0")
    page = http.get(f"/api/c/{token}")
    if page.status_code != 200:
        return page
    info = page.json()
    text = client.fill_consent(
        info["texto"]["es"],
        {"paciente": name, "profesionista": info["profesionista"], "cedula": info["cedula"]},
    )
    body = client.seal_remote_consent(
        keys.b64d(info["llave_publica"]),
        info["key_id"],
        uuid.UUID(info["expediente"]),
        uuid.uuid4(),
        {"texto": text, "nombre": name, "trazo": None},
    )
    return http.post(f"/api/c/{token}", body, content_type="application/json")


def test_patient_signs_by_link_and_hash_matches_the_text_seen(setup: Any, org: Organization) -> None:
    therapist, uid, key = setup
    created = _new_link(therapist, uid, key, dias=3).json()
    assert created["url"].endswith(f"/c/{created['token']}")
    assert database_contains(created["token"]) == []
    pending = therapist.http.get(f"/api/expedientes/{uid}/consentimientos/links").json()
    assert pending["activa"] is True and [p["tipo"] for p in pending["links"]] == ["tratamiento"]
    # No es una prueba: ni sale entre los links de pruebas ni se contesta como prueba.
    assert therapist.http.get(f"/api/expedientes/{uid}/pruebas/links").json()["links"] == []
    assert Client().get(f"/api/p/{created['token']}").status_code == 410

    signed = _sign(created["token"])
    assert signed.status_code == 200, signed.content
    stored = Consent.unscoped.get()
    assert (stored.method, stored.kind, stored.author_id) == ("link", "tratamiento", therapist.user.pk)
    assert (stored.ip, stored.user_agent) == ("127.0.0.1", "Navegador/1.0")
    assert stored.template_version_id == _version().pk
    assert RemoteLink.unscoped.get().used_at is not None
    assert therapist.http.get(f"/api/expedientes/{uid}/consentimientos/links").json()["links"] == []

    listed = therapist.http.get(f"/api/expedientes/{uid}/consentimientos").json()
    assert (listed[0]["metodo"], listed[0]["ip"], listed[0]["user_agent"]) == (
        "link",
        "127.0.0.1",
        "Navegador/1.0",
    )
    opened = client.open_remote_consent(key, uid, uuid.UUID(listed[0]["uid"]), listed[0]["sobre"])
    assert "Ana Prueba" in opened["texto"] and "{{" not in opened["texto"]
    assert therapist.user.full_name in opened["texto"]
    # Puerta de salida: el hash guardado coincide con el texto que vio el paciente, también por link.
    assert hashlib.sha256(opened["texto"].encode()).hexdigest() == listed[0]["texto_sha256"]
    with pytest.raises(CryptoError):  # el sobre va atado a su consentimiento
        client.open_remote_consent(key, uid, uuid.uuid4(), listed[0]["sobre"])
    for action in ("consentimientos.link_crear", "consentimientos.link_abrir", "consentimientos.firmar"):
        assert AuditEvent.objects.filter(action=action).count() == 1
    assert AuditEvent.objects.get(action="consentimientos.firmar").data["metodo"] == "link"


def test_used_expired_revoked_or_unknown_links_are_rejected_kindly(setup: Any) -> None:
    """Puerta de salida: un link de consentimiento usado o caducado se rechaza con un mensaje amable."""
    therapist, uid, key = setup
    used = _token(therapist, uid, key)
    assert _sign(used).status_code == 200
    expired = _token(therapist, uid, key)
    RemoteLink.unscoped.filter(token_hash=hash_token(expired)).update(expires_at=timezone.now())
    revoked = _token(therapist, uid, key)
    link_uid = RemoteLink.unscoped.get(token_hash=hash_token(revoked)).uid
    url = f"/api/expedientes/{uid}/consentimientos/links/{link_uid}"
    assert therapist.post(url, method="delete").status_code == 200
    assert AuditEvent.objects.filter(action="consentimientos.link_revocar").count() == 1

    for token in (used, expired, revoked, "x" * 22):
        page = Client().get(f"/api/c/{token}")
        assert (page.status_code, page.json()["code"]) == (410, "link_no_disponible")
        assert "Pide uno nuevo" in page.json()["detail"]
        body = {"uid": str(uuid.uuid4()), "sobre": "AQID", "texto_sha256": "0" * 64}
        assert Client().post(f"/api/c/{token}", body, content_type="application/json").status_code == 410
    assert Consent.unscoped.count() == 1
    used_uid = RemoteLink.unscoped.get(token_hash=hash_token(used)).uid
    assert (
        therapist.post(
            f"/api/expedientes/{uid}/consentimientos/links/{used_uid}", method="delete"
        ).status_code
        == 404
    )


def test_a_test_link_is_not_a_consent_link(setup: Any) -> None:
    therapist, uid, key = setup
    token = _test_token(therapist, uid, key)
    assert Client().get(f"/api/c/{token}").status_code == 410
    test_link = RemoteLink.unscoped.get().uid
    url = f"/api/expedientes/{uid}/consentimientos/links/{test_link}"
    assert therapist.post(url, method="delete").status_code == 404


def test_only_sealed_envelopes_with_a_hash_for_this_link(setup: Any) -> None:
    therapist, uid, key = setup
    token = _token(therapist, uid, key)
    info = Client().get(f"/api/c/{token}").json()
    consent_uid = uuid.uuid4()
    content = {"texto": "x", "nombre": "Ana", "trazo": None}
    # Cifrado con la llave del expediente (no sellado): el paciente no la tiene.
    plain = client.encrypt_consent(key, _latest(uid), uid, consent_uid, content)
    plain |= {"uid": str(consent_uid), "texto_sha256": "0" * 64}
    assert Client().post(f"/api/c/{token}", plain, content_type="application/json").json()["code"] == "llaves"
    other, _ = keys.new_keypair()  # sellado para otro link
    sealed = client.seal_remote_consent(other, "rec:otro:1:remota:x", uid, consent_uid, content)
    bad = Client().post(f"/api/c/{token}", sealed, content_type="application/json")
    assert (bad.status_code, bad.json()["code"]) == (400, "llaves")
    good = client.seal_remote_consent(
        keys.b64d(info["llave_publica"]), info["key_id"], uid, consent_uid, content
    )
    no_hash = {**good, "texto_sha256": "no-es-hash"}
    assert Client().post(f"/api/c/{token}", no_hash, content_type="application/json").status_code == 400
    assert Consent.unscoped.count() == 0 and RemoteLink.unscoped.get().used_at is None


def test_link_needs_a_visible_consent_template(setup: Any) -> None:
    therapist, uid, key = setup
    phq9 = _version("phq9")
    assert _new_link(therapist, uid, key, plantilla_version=phq9.pk).status_code == 400
    assert _new_link(therapist, uid, key, key_id="rec:otro:1").json()["code"] == "llave_vieja"
    assert _new_link(therapist, uid, key, dias=31).status_code == 422
    assert _new_link(therapist, uid, key, llave_publica=keys.b64e(b"corta")).json()["code"] == "llaves"


@pytest.mark.parametrize("where", ["org", "terapeuta"])
def test_own_switch_turns_off_consent_links(setup: Any, org: Organization, where: str) -> None:
    therapist, uid, key = setup
    assert check_switches(org.pk, ["consentimiento_remoto"]) == ["consentimiento_remoto"]
    token = _token(therapist, uid, key)
    Membership.unscoped.filter(user=therapist.user).update(pruebas_desactivadas=["remota"])
    assert Client().get(f"/api/c/{token}").status_code == 200  # el de pruebas no lo apaga
    if where == "org":
        Organization.objects.filter(pk=org.pk).update(pruebas_desactivadas=["consentimiento_remoto"])
    else:
        Membership.unscoped.filter(user=therapist.user).update(pruebas_desactivadas=["consentimiento_remoto"])
    assert _new_link(therapist, uid, key).json()["code"] == "desactivada"
    assert therapist.http.get(f"/api/expedientes/{uid}/consentimientos/links").json()["activa"] is False
    assert Client().get(f"/api/c/{token}").status_code == 410  # el ya enviado tampoco sirve


@pytest.mark.parametrize("role", [Role.RECEPCIONISTA, Role.AUDITOR])
def test_roles_that_cannot_send_consent_links(setup: Any, clinician: Any, role: str) -> None:
    therapist, uid, key = setup
    _token(therapist, uid, key)
    link_uid = RemoteLink.unscoped.get().uid
    other = clinician(role)
    assert _new_link(other, uid, key).status_code == 403
    assert other.http.get(f"/api/expedientes/{uid}/consentimientos/links").status_code == 403
    url = f"/api/expedientes/{uid}/consentimientos/links/{link_uid}"
    assert other.post(url, method="delete").status_code == 403


def test_server_never_sees_the_remote_name(setup: Any) -> None:
    therapist, uid, key = setup
    assert _sign(_token(therapist, uid, key), name=CANARY).status_code == 200
    assert database_contains(CANARY) == []


def test_e2e_remote_signature_does_not_open_with_any_server_key(
    org: Organization, clinician: Any, patient: Any
) -> None:
    """Puerta de salida: en modo E2E, el servidor no puede leer la firma remota."""
    admin = clinician(Role.ADMIN)
    uid, _old = _create(admin, org, [patient()])
    key = _switch_to_e2e(admin, org, uid)
    assert _sign(_token(admin, uid, key)).status_code == 200
    stored = Consent.unscoped.get()
    sobre = keys.b64e(bytes(stored.env))
    for secret in (settings.MASTER_KEY, keys.subkey(settings.MASTER_KEY, "monali:server-sign:v1")):
        with pytest.raises(CryptoError):
            client.open_remote_consent(secret, uid, stored.uid, sobre)
    assert client.open_remote_consent(key, uid, stored.uid, sobre)["nombre"] == "Ana Prueba"


def test_patient_signs_through_the_public_host(setup: Any, public_host: Client) -> None:
    therapist, uid, key = setup
    assert public_host.get("/c/abc").status_code == 200
    assert _sign(_token(therapist, uid, key), http=public_host).status_code == 200
