"""Fase 8d: una prueba contestada en papel se guarda con su escaneo cifrado y, si se
quiere, sus respuestas; y todo resultado puede quedar ligado a la cita en que se aplicó."""

import uuid
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone

from apps.assessments.models import Result
from apps.audit.models import AuditEvent
from apps.orgs.models import Organization
from apps.patients.models import Patient
from apps.records import client
from apps.records.models import RecordPatient
from apps.scheduling.models import Appointment, AppointmentType
from apps.templates_engine.models import Template
from tests.assessments.test_remote import _answer, _token
from tests.assessments.test_results import CALM, _apply, _key_id
from tests.conftest import database_contains
from tests.records.conftest import Clinician
from tests.records.test_api import _create
from tests.records.test_notes import SOAP_OK, _save

pytestmark = pytest.mark.django_db

CANARY = b"CANARIO-3307"
PDF = b"%PDF-1.4\n" + CANARY + b"\n%%EOF\n"


@pytest.fixture(autouse=True)
def _files(tmp_path: Path) -> Any:
    cache.clear()  # el límite por IP de los links remotos vive en el caché
    with override_settings(ADJUNTOS_DIR=str(tmp_path)):
        yield


@pytest.fixture
def setup(org: Organization, clinician: Any, patient: Any) -> tuple[Clinician, uuid.UUID, bytes]:
    therapist = clinician()
    uid, key = _create(therapist, org, [patient()])
    return therapist, uid, key


def _upload(who: Clinician, uid: uuid.UUID, key: bytes) -> str:
    parts = client.encrypt_attachment(key, _key_id(uid), uid, "phq9-papel.pdf", PDF)
    form = {
        "adjunto_uid": parts["uid"],
        "meta": parts["meta"],
        "archivo": SimpleUploadedFile("x.bin", parts["archivo"]),
        "firma": client.sign_attachment(who.private, uid, parts),
    }
    assert who.http.post(f"/api/expedientes/{uid}/adjuntos", form).status_code == 200
    return str(parts["uid"])


def _appointment(org: Organization, who: Clinician, patient: Patient, hours: int = 0) -> Appointment:
    kind = AppointmentType.unscoped.create(
        organization=org, name="Aplicación PHQ-9", duration_minutes=30, price=Decimal("0"), color="#336699"
    )
    start = timezone.now() + timedelta(hours=hours)  # la base impide dos citas a la vez
    appointment: Appointment = Appointment.unscoped.create(
        organization=org,
        therapist=who.user,
        patient=patient,
        type=kind,
        start=start,
        end=start + timedelta(minutes=30),
        created_by=who.user,
    )
    return appointment


def _apply_with(who: Clinician, uid: uuid.UUID, key: bytes, data: dict[str, Any], **extra: Any) -> Any:
    """Como _apply, pero con los campos nuevos (adjunto, cita) en el cuerpo."""
    template = Template.objects.get(organization__isnull=True, key="phq9")
    result_uid = uuid.uuid4()
    body = client.encrypt_result(
        key,
        _key_id(uid),
        uid,
        result_uid,
        {"alertas": [], **data},
        template_id=template.pk,
        template_version=1,
    )
    return who.post(f"/api/expedientes/{uid}/pruebas/{result_uid}", {**body, **extra})


def _patient_of(uid: uuid.UUID) -> Patient:
    patient: Patient = RecordPatient.unscoped.get(record__uid=uid).patient
    return patient


def test_paper_result_with_scan_and_no_answers(setup: Any) -> None:
    therapist, uid, key = setup
    scan = _upload(therapist, uid, key)
    response = _apply_with(therapist, uid, key, {"respuestas": {}, "puntajes": {}}, adjunto=scan)
    assert response.status_code == 200, response.content
    out = response.json()
    assert (out["origen"], out["adjunto"], out["cita"]) == ("papel", scan, None)
    listed = therapist.http.get(f"/api/expedientes/{uid}/pruebas").json()
    assert listed[0]["adjunto"] == scan
    assert AuditEvent.objects.get(action="pruebas.aplicar").data["adjunto"] == scan
    # El escaneo solo existe cifrado: ni la base ni el volumen lo tienen en claro.
    assert database_contains(CANARY.decode()) == []


def test_session_result_keeps_its_origin(setup: Any) -> None:
    therapist, uid, key = setup
    out = _apply(therapist, uid, key, CALM).json()
    assert (out["origen"], out["adjunto"], out["cita"]) == ("sesion", None, None)


def test_scan_must_belong_to_the_same_record(setup: Any, org: Organization, patient: Any) -> None:
    therapist, uid, key = setup
    other_uid, other_key = _create(therapist, org, [patient("Otra")])
    foreign = _upload(therapist, other_uid, other_key)
    response = _apply_with(therapist, uid, key, CALM, adjunto=foreign)
    assert (response.status_code, response.json()["code"]) == (400, "adjunto")
    response = _apply_with(therapist, uid, key, CALM, adjunto=str(uuid.uuid4()))
    assert response.json()["code"] == "adjunto"
    assert not Result.unscoped.exists()


def test_a_note_attachment_is_not_a_scan(setup: Any) -> None:
    """Fase 9a: un adjunto de una nota es de esa nota; no se reutiliza como escaneo de una prueba."""
    therapist, uid, key = setup
    note = uuid.uuid4()
    _save(therapist, uid, key, note, 1, SOAP_OK)
    parts = client.encrypt_attachment(key, _key_id(uid), uid, "a.pdf", PDF, parent=client.note_parent(note))
    form = {
        "adjunto_uid": parts["uid"],
        "meta": parts["meta"],
        "archivo": SimpleUploadedFile("x.bin", parts["archivo"]),
        "nota": str(note),
        "firma": client.sign_attachment(therapist.private, uid, parts, note),
    }
    assert therapist.http.post(f"/api/expedientes/{uid}/adjuntos", form).status_code == 200
    response = _apply_with(therapist, uid, key, CALM, adjunto=parts["uid"])
    assert response.json()["code"] == "adjunto"


def test_result_linked_to_an_appointment_of_the_record(setup: Any, org: Organization, patient: Any) -> None:
    therapist, uid, key = setup
    mine = _appointment(org, therapist, _patient_of(uid))
    out = _apply_with(therapist, uid, key, CALM, cita=str(mine.uid)).json()
    assert out["cita"] == str(mine.uid)
    someone_else = _appointment(org, therapist, patient("Ajena"), hours=2)
    response = _apply_with(therapist, uid, key, CALM, cita=str(someone_else.uid))
    assert (response.status_code, response.json()["code"]) == (400, "cita")


def test_remote_result_carries_the_appointment_of_its_link(setup: Any, org: Organization) -> None:
    therapist, uid, key = setup
    appointment = _appointment(org, therapist, _patient_of(uid))
    token = _token(therapist, uid, key, cita=str(appointment.uid))
    assert _answer(token, CALM).status_code == 200
    listed = therapist.http.get(f"/api/expedientes/{uid}/pruebas").json()
    assert (listed[0]["origen"], listed[0]["cita"]) == ("remota", str(appointment.uid))


def test_link_rejects_an_appointment_of_another_patient(setup: Any, org: Organization, patient: Any) -> None:
    from tests.assessments.test_remote import _new_link

    therapist, uid, key = setup
    other = _appointment(org, therapist, patient("Ajena"))
    response = _new_link(therapist, uid, key, cita=str(other.uid))
    assert (response.status_code, response.json()["code"]) == (400, "cita")


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (Appointment.Status.SOLICITADA, Appointment.Status.COMPLETADA),
        (Appointment.Status.CONFIRMADA, Appointment.Status.COMPLETADA),
        (Appointment.Status.CANCELADA, Appointment.Status.CANCELADA),
        (Appointment.Status.NO_ASISTIO, Appointment.Status.NO_ASISTIO),
    ],
)
def test_applying_completes_the_appointment(setup: Any, org: Organization, before: str, after: str) -> None:
    """Aplicar la prueba es atender la cita; una cancelada o con inasistencia no se toca."""
    therapist, uid, key = setup
    appointment = _appointment(org, therapist, _patient_of(uid))
    Appointment.unscoped.filter(pk=appointment.pk).update(status=before)
    assert _apply_with(therapist, uid, key, CALM, cita=str(appointment.uid)).status_code == 200
    appointment.refresh_from_db()
    assert appointment.status == after
    completed = AuditEvent.objects.filter(action="agenda.editar", data__por="prueba").count()
    assert completed == (1 if after == Appointment.Status.COMPLETADA else 0)
    if after == Appointment.Status.COMPLETADA:
        assert Patient.unscoped.get(pk=appointment.patient_id).last_attended_at is not None


def test_remote_answer_completes_the_appointment(setup: Any, org: Organization) -> None:
    therapist, uid, key = setup
    appointment = _appointment(org, therapist, _patient_of(uid))
    assert _answer(_token(therapist, uid, key, cita=str(appointment.uid)), CALM).status_code == 200
    appointment.refresh_from_db()
    assert appointment.status == Appointment.Status.COMPLETADA
