"""Correcciones de la revisión con ojos frescos de la fase 3b (una prueba por hallazgo)."""

from pathlib import Path
from typing import Any

from django.test import override_settings

from apps.audit.models import AuditEvent
from apps.crypto import envelope as env
from apps.crypto import keys, services
from apps.orgs.models import Organization, Role
from apps.patients.models import Patient
from apps.records import client
from tests.records.conftest import Clinician
from tests.records.test_api import PDF, _create, _file


def test_write_with_a_revoked_key_version_is_refused(org: Organization, clinician: Any, patient: Any) -> None:
    """H1: aunque el cliente preparó el sobre con la versión 1, tras una revocación ya no entra."""
    owner, other = clinician(), clinician()
    uid, record_key = _create(owner, org, [patient()])
    latest = services.latest_record_key(uid)
    assert latest is not None
    sealed = keys.b64e(env.seal(other.public, latest.key_id, record_key))
    owner.post(f"/api/expedientes/{uid}/acceso", {"usuario": other.user.pk, "sobre": sealed})
    stale = client.encrypt_section(record_key, latest.key_id, uid, "historia", 1, {"motivo": "tarde"})
    owner.http.delete(f"/api/expedientes/{uid}/acceso/{other.user.pk}")
    response = owner.post(f"/api/expedientes/{uid}/secciones/historia", stale)
    assert (response.status_code, response.json()["code"]) == (409, "llave_vieja")


def test_only_owner_or_admin_shares_revokes_and_rotates(
    org: Organization, clinician: Any, patient: Any
) -> None:
    """H3: el responsable o un admin administran el acceso; nadie reemplaza entregas."""
    owner, consultant, third = clinician(), clinician(), clinician()
    uid, record_key = _create(owner, org, [patient()])
    latest = services.latest_record_key(uid)
    assert latest is not None

    def seal_for(who: Clinician) -> str:
        return keys.b64e(env.seal(who.public, latest.key_id, record_key))

    url = f"/api/expedientes/{uid}/acceso"
    assert owner.post(url, {"usuario": consultant.user.pk, "sobre": seal_for(consultant)}).status_code == 200
    again = owner.post(url, {"usuario": consultant.user.pk, "sobre": seal_for(consultant)})
    assert again.json()["code"] == "llaves"  # no se reemplaza una entrega existente
    event = AuditEvent.objects.filter(action="crypto.expediente_entrega").last()
    assert event is not None and event.data == {"usuario": consultant.user.pk}

    denied = [
        consultant.post(url, {"usuario": third.user.pk, "sobre": seal_for(third)}),
        consultant.http.delete(f"{url}/{owner.user.pk}"),
        consultant.post(f"/api/expedientes/{uid}/llave", {"entregas": {}}),
    ]
    assert [(r.status_code, r.json()["code"]) for r in denied] == [(403, "responsable")] * 3
    keep_owner = owner.http.delete(f"{url}/{owner.user.pk}")
    assert (keep_owner.status_code, keep_owner.json()["code"]) == (409, "responsable")

    org_key, org_key_id = owner.org_key()
    only_owner = client.new_record(
        keys.random_key(), {owner.user.pk: owner.public}, org_key=org_key, org_key_id=org_key_id,
        record_uid=uid, version=2,
    )  # fmt: skip
    dropped = owner.post(
        f"/api/expedientes/{uid}/llave", {k: only_owner[k] for k in ("copia_org", "entregas")}
    )
    assert dropped.json()["code"] == "llaves"  # la rotación no deja fuera a nadie en silencio


def test_admin_reassigns_the_owner_with_the_org_copy(org: Organization, clinician: Any, patient: Any) -> None:
    """M1: con la política "clinic" un admin recupera un expediente sin tener entrega."""
    owner, successor, admin = clinician(), clinician(), clinician(Role.ADMIN)
    uid, record_key = _create(owner, org, [patient()])
    copy = admin.http.get(f"/api/expedientes/{uid}/copia").json()
    org_key, _key_id = admin.org_key()
    opened = env.decrypt(org_key, keys.b64d(copy["copia"]), keys.record_context(copy["key_id"]))
    assert opened == record_key
    sealed = keys.b64e(env.seal(successor.public, copy["key_id"], opened))
    url = f"/api/expedientes/{uid}/responsable"
    assert admin.post(url, {"usuario": successor.user.pk}).json()["code"] == "llaves"  # falta su entrega
    assert (
        admin.post(url, {"usuario": successor.user.pk, "sobre": sealed}).json()["responsable"]
        == successor.user.pk
    )
    assert successor.record_keys(uid)[copy["key_id"]] == record_key
    assert (
        admin.post(url, {"usuario": owner.user.pk}).json()["responsable"] == owner.user.pk
    )  # ya tenía entrega
    assert owner.post(url, {"usuario": successor.user.pk}).status_code == 403  # solo admin

    Organization.objects.filter(pk=org.pk).update(patient_ownership=Organization.Ownership.THERAPIST)
    body = client.new_record(keys.random_key(), {owner.user.pk: owner.public})
    assert owner.post("/api/expedientes", {"pacientes": [patient().pk], **body}).status_code == 200
    no_copy = admin.http.get(f"/api/expedientes/{body['record_uid']}/copia")
    assert (no_copy.status_code, no_copy.json()["code"]) == (409, "sin_copia")


def test_malformed_input_is_400_not_500(
    org: Organization, clinician: Any, patient: Any, tmp_path: Path
) -> None:
    """M2: base64 o sobres inválidos son 400, y no queda nada a medias."""
    therapist = clinician()
    uid, record_key = _create(therapist, org, [patient()])
    url = f"/api/expedientes/{uid}"
    assert (
        therapist.post(f"{url}/secciones/historia", {"version": 1, "sobre": "A"}).json()["code"] == "llaves"
    )
    assert therapist.post(f"{url}/acceso", {"usuario": 1, "sobre": "A"}).json()["code"] == "llaves"
    latest = services.latest_record_key(uid)
    assert latest is not None
    sealed = keys.b64e(env.seal(therapist.public, latest.key_id, b"x"))
    assert (
        therapist.post(f"{url}/secciones/historia", {"version": 1, "sobre": sealed}).json()["code"]
        == "llaves"
    )
    parts = client.encrypt_attachment(record_key, latest.key_id, uid, "a.pdf", PDF)
    firma = client.sign_attachment(therapist.private, uid, parts)
    with override_settings(ADJUNTOS_DIR=str(tmp_path)):
        bad_meta = {
            "adjunto_uid": parts["uid"],
            "meta": "A",
            "archivo": _file(parts["archivo"]),
            "firma": firma,
        }
        assert therapist.http.post(f"{url}/adjuntos", bad_meta).json()["code"] == "llaves"
        other_key = client.encrypt_attachment(record_key, "rec:otra:1", uid, "a.pdf", PDF)
        mixed = {**bad_meta, "meta": other_key["meta"], "archivo": _file(parts["archivo"])}
        assert therapist.http.post(f"{url}/adjuntos", mixed).json()["code"] == "llaves"
        assert not [f for f in tmp_path.rglob("*") if f.is_file()]
    org_key, org_key_id = therapist.org_key()
    body = client.new_record(
        keys.random_key(), {therapist.user.pk: therapist.public}, org_key=org_key, org_key_id=org_key_id
    )
    created = therapist.post("/api/expedientes", {"pacientes": [patient().pk], **body, "copia_org": "A"})
    assert (created.status_code, created.json()["code"]) == (400, "llaves")


def test_attachment_files_stay_in_sync(
    org: Organization, clinician: Any, patient: Any, tmp_path: Path
) -> None:
    """M3/M4: el archivo desaparecido es 404; un reintento con el mismo uid no deja archivos sueltos."""
    therapist = clinician()
    uid, record_key = _create(therapist, org, [patient()])
    latest = services.latest_record_key(uid)
    assert latest is not None
    parts = client.encrypt_attachment(record_key, latest.key_id, uid, "a.png", b"\x89PNG\r\n\x1a\nIHDR")
    form = {
        "adjunto_uid": parts["uid"],
        "meta": parts["meta"],
        "firma": client.sign_attachment(therapist.private, uid, parts),
    }
    url = f"/api/expedientes/{uid}/adjuntos"
    with override_settings(ADJUNTOS_DIR=str(tmp_path)):
        assert therapist.http.post(url, {**form, "archivo": _file(parts["archivo"])}).status_code == 200
        assert therapist.http.post(url, {**form, "archivo": _file(parts["archivo"])}).status_code == 409
        assert len([f for f in tmp_path.rglob("*") if f.is_file()]) == 1
        for f in tmp_path.rglob("*.bin"):
            f.unlink()
        assert therapist.http.get(f"{url}/{parts['uid']}").status_code == 404


def test_oversized_bodies_are_refused_before_reading(clinician: Any) -> None:
    """M4: el middleware corta por Content-Length: el archivo nunca llega a /tmp."""
    therapist = clinician()
    with override_settings(ADJUNTO_MAX_MB=0):
        response = therapist.http.post(
            "/api/expedientes", data=b"x" * (2 * 1024 * 1024), content_type="text/plain"
        )
    assert (response.status_code, response.json()["code"]) == (413, "tamano")


def test_attempts_on_blocked_patients_through_records_are_audited(
    org: Organization, clinician: Any, patient: Any
) -> None:
    """M5: también desde la API de expedientes cada intento sobre un bloqueado queda registrado."""
    therapist = clinician()
    p = patient()
    Patient.unscoped.filter(pk=p.pk).update(blocked_at="2026-01-01T00:00:00Z")
    body = client.new_record(keys.random_key(), {therapist.user.pk: therapist.public})
    assert therapist.post("/api/expedientes", {"pacientes": [p.pk], **body}).status_code == 400
    therapist.http.get(f"/api/expedientes?paciente={p.pk}")
    assert AuditEvent.objects.filter(action="pacientes.acceso_bloqueado", object_id=str(p.pk)).count() == 2
