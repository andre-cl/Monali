"""Audio guardado (fase 13f).

Por omisión el audio se descarta (13e). Si el terapeuta enciende su interruptor, el navegador sube
el audio cifrado como adjunto del borrador con `?audio=1`: pide el interruptor y el consentimiento
de grabación vigente, y usa el límite de la transcripción en vez del de los adjuntos.
"""

import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from django.test import override_settings

from apps.audit.models import AuditEvent
from apps.orgs.models import Membership, Organization, Role
from apps.records import client
from apps.records.models import Attachment, Consent
from tests.ai.test_transcripcion import AUDIO
from tests.records.conftest import Clinician
from tests.records.test_api import _file
from tests.records.test_notes import SOAP_OK, _key_id, _save, _sign

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _volume(tmp_path: Path) -> Any:
    with override_settings(ADJUNTOS_DIR=str(tmp_path)):
        yield tmp_path


def _switch(who: Clinician, on: bool) -> Any:
    return who.post("/api/ia/mi-audio", {"guardar": on}, method="put")


def _draft(who: Clinician, uid: uuid.UUID) -> uuid.UUID:
    key = next(iter(who.record_keys(uid).values()))
    note = uuid.uuid4()
    assert _save(who, uid, key, note, 1, SOAP_OK).status_code == 200
    return note


def _upload_audio(
    who: Clinician, uid: uuid.UUID, note: uuid.UUID, content: bytes = AUDIO, audio: bool = True
) -> Any:
    key = next(iter(who.record_keys(uid).values()))
    parent = client.note_parent(note)
    parts = client.encrypt_attachment(
        key, _key_id(uid), uid, "sesion.webm", content, parent=parent, audio=True
    )
    data = {
        "adjunto_uid": parts["uid"],
        "meta": parts["meta"],
        "archivo": _file(parts["archivo"]),
        "firma": client.sign_attachment(who.private, uid, parts, note),
        "nota": str(note),
    }
    query = "?audio=1" if audio else ""
    return who.http.post(f"/api/expedientes/{uid}/adjuntos{query}", data)


def test_new_membership_discards_audio_by_default(grabacion: tuple[Clinician, uuid.UUID]) -> None:
    therapist, uid = grabacion
    assert therapist.http.get("/api/ia/mi-audio").json() == {"guardar": False}
    status = therapist.http.get(f"/api/ia/expedientes/{uid}/transcripcion").json()
    assert status["guardar_audio"] is False


def test_switch_is_per_person_and_audited(
    grabacion: tuple[Clinician, uuid.UUID], clinician: Callable[..., Clinician]
) -> None:
    therapist, _uid = grabacion
    other = clinician(Role.TERAPEUTA)
    assert _switch(therapist, True).json() == {"guardar": True}
    assert therapist.http.get("/api/ia/mi-audio").json() == {"guardar": True}
    assert other.http.get("/api/ia/mi-audio").json() == {"guardar": False}
    assert AuditEvent.objects.get(action="ia.audio").data == {"guardar": True}


def test_audio_needs_the_switch(grabacion: tuple[Clinician, uuid.UUID]) -> None:
    therapist, uid = grabacion
    note = _draft(therapist, uid)
    res = _upload_audio(therapist, uid, note)
    assert res.status_code == 403 and res.json()["code"] == "audio"
    assert not Attachment.unscoped.exists()


def test_audio_needs_recording_consent(grabacion: tuple[Clinician, uuid.UUID]) -> None:
    therapist, uid = grabacion
    _switch(therapist, True)
    note = _draft(therapist, uid)
    consent = Consent.unscoped.get(record__uid=uid, kind=Consent.Kind.GRABACION)
    assert therapist.post(f"/api/expedientes/{uid}/consentimientos/{consent.uid}/revocar").status_code == 200
    res = _upload_audio(therapist, uid, note)
    assert res.status_code == 403 and res.json()["code"] == "sin_consentimiento"
    assert not Attachment.unscoped.exists()


def test_saved_audio_is_an_encrypted_attachment_of_the_draft(
    grabacion: tuple[Clinician, uuid.UUID], _volume: Path
) -> None:
    therapist, uid = grabacion
    _switch(therapist, True)
    note = _draft(therapist, uid)
    res = _upload_audio(therapist, uid, note)
    assert res.status_code == 200, res.content
    attachment = Attachment.unscoped.get(uid=res.json()["uid"])
    assert attachment.note is not None and attachment.note.uid == note
    for path in _volume.rglob("*"):
        if path.is_file():
            assert b"CANARIO-AUDIO" not in path.read_bytes()
    event = AuditEvent.objects.get(action="expedientes.adjunto")
    assert event.data == {"adjunto": str(attachment.uid), "nota": str(note), "audio": True}


def test_audio_has_its_own_size_limit(grabacion: tuple[Clinician, uuid.UUID]) -> None:
    therapist, uid = grabacion
    _switch(therapist, True)
    note = _draft(therapist, uid)
    big = AUDIO + b"\x00" * (2 * 1024 * 1024)
    with override_settings(ADJUNTO_MAX_MB=1, TRANSCRIPCION_MAX_MB=3):
        assert _upload_audio(therapist, uid, note, big, audio=False).status_code == 413
        assert _upload_audio(therapist, uid, note, big).status_code == 200
    with override_settings(ADJUNTO_MAX_MB=10, TRANSCRIPCION_MAX_MB=1):
        assert _upload_audio(therapist, uid, note, big).status_code == 413


def test_signed_note_takes_no_audio(grabacion: tuple[Clinician, uuid.UUID]) -> None:
    therapist, uid = grabacion
    _switch(therapist, True)
    note = _draft(therapist, uid)
    assert _sign(therapist, uid, note, 1).status_code == 200
    assert _upload_audio(therapist, uid, note).status_code == 409


def test_switch_lives_in_the_membership(grabacion: tuple[Clinician, uuid.UUID], org: Organization) -> None:
    therapist, _uid = grabacion
    _switch(therapist, True)
    assert Membership.unscoped.get(user=therapist.user, organization=org).guardar_audio is True
