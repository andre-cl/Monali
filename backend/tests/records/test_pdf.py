"""Fase 7a: el PDF se arma en el navegador; el servidor solo registra la exportación y da
nombre y cédula del autor de cada nota."""

import uuid
from typing import Any

import pytest

from apps.audit.models import AuditEvent
from apps.orgs.models import Organization, Role
from tests.records.conftest import Clinician
from tests.records.test_api import _create
from tests.records.test_notes import SOAP_OK, _save, _sign

pytestmark = pytest.mark.django_db


@pytest.fixture
def setup(org: Organization, clinician: Any, patient: Any) -> tuple[Clinician, uuid.UUID, bytes]:
    therapist = clinician()
    uid, key = _create(therapist, org, [patient()])
    return therapist, uid, key


def _pdf(who: Clinician, uid: Any, **body: Any) -> Any:
    return who.post(f"/api/expedientes/{uid}/pdf", body)


def test_export_is_audited_with_its_kind(setup: Any) -> None:
    therapist, uid, _key = setup
    assert _pdf(therapist, uid, tipo="expediente").status_code == 204
    assert _pdf(therapist, uid, tipo="resumen").status_code == 204
    events = AuditEvent.objects.filter(action="expedientes.pdf").order_by("id")
    assert [e.data for e in events] == [{"tipo": "expediente"}, {"tipo": "resumen"}]
    assert {(e.actor_id, e.object_id) for e in events} == {(therapist.user.pk, str(events[0].object_id))}


def test_note_export_names_a_signed_note_of_this_record(setup: Any) -> None:
    therapist, uid, key = setup
    note = uuid.uuid4()
    _save(therapist, uid, key, note, 1, SOAP_OK)
    # Un borrador no se exporta: el PDF lleva el hash de la firma.
    assert _pdf(therapist, uid, tipo="nota", nota=str(note)).status_code == 404
    _sign(therapist, uid, note, 1)
    assert _pdf(therapist, uid, tipo="nota", nota=str(note)).status_code == 204
    assert AuditEvent.objects.get(action="expedientes.pdf").data == {"tipo": "nota", "nota": str(note)}
    assert _pdf(therapist, uid, tipo="nota", nota=str(uuid.uuid4())).status_code == 404
    assert _pdf(therapist, uid, tipo="nota").status_code == 404  # tipo nota sin nota


def test_bad_kind_is_rejected(setup: Any) -> None:
    therapist, uid, _key = setup
    assert _pdf(therapist, uid, tipo="todo").status_code == 422
    assert not AuditEvent.objects.filter(action="expedientes.pdf").exists()


def test_export_needs_access_and_permission(setup: Any, clinician: Any) -> None:
    _therapist, uid, _key = setup
    outsider = clinician()  # misma organización, sin entrega del expediente
    assert _pdf(outsider, uid, tipo="expediente").status_code == 404
    receptionist = clinician(Role.RECEPCIONISTA)
    assert _pdf(receptionist, uid, tipo="expediente").status_code == 403
    assert not AuditEvent.objects.filter(action="expedientes.pdf").exists()


def test_notes_carry_author_name_and_professional_id(setup: Any) -> None:
    therapist, uid, key = setup
    therapist.user.professional_id = "12345678"
    therapist.user.save()
    note = uuid.uuid4()
    _save(therapist, uid, key, note, 1, SOAP_OK)
    _sign(therapist, uid, note, 1)
    listed = therapist.http.get(f"/api/expedientes/{uid}/notas").json()
    assert listed[0]["autor_nombre"] == therapist.user.full_name
    assert listed[0]["autor_cedula"] == "12345678"
