"""Transcripción de sesiones (fase 13e).

El audio llega crudo en el cuerpo y solo vive en memoria: se manda al servicio de transcripción
(compatible con /v1/audio/transcriptions) y se descarta. Sin consentimiento de grabación, 403;
sin confirmar, el proveedor no recibe nada. El texto vuelve al navegador, que lo cifra en el
sobre de un borrador nuevo.
"""

import tempfile
import uuid
from pathlib import Path
from typing import Any

import pytest
from django.conf import settings
from django.db import connection
from django.test import override_settings

from apps.ai import services
from apps.ai.providers import AiError
from apps.audit.models import AuditEvent
from apps.orgs.models import Organization
from apps.records.models import Consent, Note
from tests.ai.conftest import WHISPER
from tests.ai.test_funciones import OLLAMA, _consent
from tests.conftest import database_contains
from tests.notifications.conftest import FakeAPI
from tests.records.conftest import Clinician
from tests.records.test_notes import SOAP_OK, _save, _sign

pytestmark = pytest.mark.django_db

CANARIO = b"CANARIO-AUDIO-7f3a9c"
AUDIO = b"\x1aE\xdf\xa3" + b"\x00" * 64 + CANARIO + b"\x00" * 64  # parece webm; lleva el canario


def _transcribe(who: Clinician, uid: uuid.UUID, audio: bytes = AUDIO, confirmado: bool = True) -> Any:
    query = "?confirmado=true" if confirmado else ""
    return who.http.post(
        f"/api/ia/expedientes/{uid}/transcribir{query}", data=audio, content_type="audio/webm"
    )


def test_transcribes_after_confirmation_and_logs_without_content(
    grabacion: tuple[Clinician, uuid.UUID], api: FakeAPI
) -> None:
    therapist, uid = grabacion
    assert therapist.http.get(f"/api/ia/expedientes/{uid}/transcripcion").json() == {
        "local": True,
        "directo": None,
        "guardar_audio": False,
    }
    res = _transcribe(therapist, uid)
    assert res.status_code == 200, res.content
    assert res.json() == {"texto": "Paciente: hoy dormí mejor."}
    [(method, url, body, _headers)] = api.calls
    assert (method, url) == ("POST", "http://whisper:8080/v1/audio/transcriptions")
    assert AUDIO in body and b'name="model"\r\n\r\nwhisper-1' in body
    assert b'filename="sesion.webm"' in body
    event = AuditEvent.objects.get(action="ia.transcribir")
    assert event.data == {"expediente": str(uid), "local": True, "bytes": len(AUDIO)}
    assert "dormí" not in str(event.data)


def test_no_recording_consent_means_403_and_nothing_sent(
    grabacion: tuple[Clinician, uuid.UUID], api: FakeAPI
) -> None:
    """Puerta 13: sin consentimiento de grabación no se puede grabar ni subir audio."""
    therapist, uid = grabacion
    consent = Consent.unscoped.get(record__uid=uid, kind=Consent.Kind.GRABACION)
    assert therapist.post(f"/api/expedientes/{uid}/consentimientos/{consent.uid}/revocar").status_code == 200
    for res in (therapist.http.get(f"/api/ia/expedientes/{uid}/transcripcion"), _transcribe(therapist, uid)):
        assert res.status_code == 403 and res.json()["code"] == "sin_consentimiento"
    # El de uso de IA no basta: la grabación pide el suyo.
    _consent(uid, therapist.user)
    assert _transcribe(therapist, uid).status_code == 403
    assert api.calls == []


def test_fake_provider_receives_audio_only_after_confirmation(
    grabacion: tuple[Clinician, uuid.UUID], api: FakeAPI
) -> None:
    """Puerta 13: un proveedor de transcripción simulado recibe audio solo después de la confirmación."""
    therapist, uid = grabacion
    res = _transcribe(therapist, uid, confirmado=False)
    assert res.status_code == 422 and res.json()["code"] == "confirmacion"
    assert api.calls == []
    assert _transcribe(therapist, uid).status_code == 200
    assert len(api.calls) == 1


def test_discarded_audio_never_reaches_disk_or_database(
    grabacion: tuple[Clinician, uuid.UUID], tmp_path: Path
) -> None:
    """Puerta 13: con «descartar», ningún byte de audio llega al disco ni a la base (canario).
    Audio de 3 MB: arriba de los 2.5 MB con que Django manda un multipart a /tmp."""
    therapist, uid = grabacion
    big = AUDIO + b"\x00" * (3 * 1024 * 1024)
    temp = Path(tempfile.gettempdir())
    before = {p for p in temp.rglob("*") if p.is_file()} if temp.exists() else set()
    with override_settings(ADJUNTOS_DIR=str(tmp_path)):
        assert _transcribe(therapist, uid, big).status_code == 200
    new = [p for p in temp.rglob("*") if p.is_file() and p not in before]
    for path in [*new, *tmp_path.rglob("*")]:
        if path.is_file():
            assert CANARIO not in path.read_bytes(), path
    assert database_contains(CANARIO.decode()) == []
    if connection.vendor == "sqlite" and settings.DATABASES["default"]["NAME"] not in ("", ":memory:"):
        db = Path(str(settings.DATABASES["default"]["NAME"]))
        assert not db.exists() or CANARIO not in db.read_bytes()


def test_audio_over_the_limit_is_rejected_before_reading(
    grabacion: tuple[Clinician, uuid.UUID], api: FakeAPI
) -> None:
    therapist, uid = grabacion
    with override_settings(TRANSCRIPCION_MAX_MB=1):
        res = _transcribe(therapist, uid, b"\x00" * (2 * 1024 * 1024))
    assert res.status_code == 413
    assert api.calls == []


def test_missing_transcription_service_is_422(
    org: Organization, grabacion: tuple[Clinician, uuid.UUID], api: FakeAPI
) -> None:
    therapist, uid = grabacion
    services.save(org, True, *OLLAMA, "")  # sin transcripción
    res = _transcribe(therapist, uid)
    assert res.status_code == 422 and res.json()["code"] == "ia"
    services.save(org, False, *OLLAMA, "", **WHISPER)  # IA apagada
    assert _transcribe(therapist, uid).status_code == 422
    assert api.calls == []


def test_e2e_audio_never_goes_through_server(
    org: Organization, grabacion: tuple[Clinician, uuid.UUID], api: FakeAPI
) -> None:
    therapist, uid = grabacion
    Organization.objects.filter(pk=org.pk).update(encryption=Organization.Encryption.E2E)
    res = _transcribe(therapist, uid)
    assert res.status_code == 422 and res.json()["code"] == "ia_e2e"
    status = therapist.http.get(f"/api/ia/expedientes/{uid}/transcripcion")
    assert status.status_code == 422 and status.json()["code"] == "ia_e2e"
    with override_settings(IA_NAVEGADOR=["http://whisper:8080"]):
        assert therapist.http.get(f"/api/ia/expedientes/{uid}/transcripcion").json() == {
            "local": True,
            "directo": {"base_url": "http://whisper:8080/v1", "modelo": "whisper-1"},
            "guardar_audio": False,
        }
        uso = therapist.post(f"/api/ia/expedientes/{uid}/transcripcion/uso")
        assert uso.status_code == 204
        services.save(org, True, *OLLAMA, "", **WHISPER, stt_key="llave")  # con llave, nunca directo
        assert therapist.http.get(f"/api/ia/expedientes/{uid}/transcripcion").status_code == 422
    event = AuditEvent.objects.get(action="ia.transcribir")
    assert event.data == {"expediente": str(uid), "local": True, "directo": True}
    assert api.calls == []


def test_config_keeps_transcription_key_private(org: Organization) -> None:
    services.save(org, True, *OLLAMA, "", **WHISPER, stt_key="secreta")
    view = services.public_view(org)
    assert view["transcripcion_url"] == WHISPER["stt_url"]
    assert view["transcripcion_modelo"] == "whisper-1"
    assert view["transcripcion_llave_guardada"] is True and view["transcripcion_local"] is True
    assert "secreta" not in str(view)
    services.save(org, True, *OLLAMA, "", **WHISPER)  # llave vacía: se conserva
    assert services.stt_provider(org).key == "secreta"


def test_cloud_transcription_needs_https(org: Organization) -> None:
    with pytest.raises(AiError):
        services.save(org, True, *OLLAMA, "", stt_url="http://api.example.com/v1", stt_model="w")


def test_summary_never_creates_or_modifies_a_signed_note(
    grabacion: tuple[Clinician, uuid.UUID], org: Organization
) -> None:
    """Puerta 13: el resumen nunca crea ni modifica una nota firmada. El borrador lo crea el
    navegador con la ruta de siempre (rev 1 de un uid nuevo); sobre una firmada, 409."""
    therapist, uid = grabacion
    key = next(iter(therapist.record_keys(uid).values()))
    note = uuid.uuid4()
    assert _save(therapist, uid, key, note, 1, SOAP_OK).status_code == 200
    assert _sign(therapist, uid, note, 1).status_code == 200
    for rev in (1, 2):
        res = _save(therapist, uid, key, note, rev, {"subjetivo": "Resumen generado por IA"})
        assert res.status_code == 409
    assert Note.unscoped.get(uid=note).rev == 1
