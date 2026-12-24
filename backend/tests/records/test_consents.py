"""Fase 9b: consentimientos firmados en sesión o en papel. Inmutables (API, ORM y SQL directo),
salvo revocarlos una sola vez; el hash guardado es el del texto que vio el paciente."""

import hashlib
import uuid
from pathlib import Path
from typing import Any

import pytest
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.test import override_settings

from apps.audit.models import AuditEvent
from apps.orgs.models import Organization, Role
from apps.patients.models import Patient
from apps.records import client
from apps.records.models import Consent, Record
from apps.records.triggers import CONSENT_COLUMNS
from apps.templates_engine.models import Template
from tests.conftest import database_contains
from tests.records.conftest import Clinician
from tests.records.test_api import _create
from tests.records.test_note_attachments import _upload
from tests.records.test_notes import _key_id

pytestmark = pytest.mark.django_db

CANARY = "CANARIO-9b41"


@pytest.fixture(autouse=True)
def _volume(tmp_path: Path) -> Any:
    with override_settings(ADJUNTOS_DIR=str(tmp_path)):
        yield tmp_path


@pytest.fixture
def setup(org: Organization, clinician: Any, patient: Any) -> tuple[Clinician, uuid.UUID, bytes]:
    therapist = clinician()
    uid, key = _create(therapist, org, [patient()])
    return therapist, uid, key


def _template() -> Any:
    return Template.objects.get(organization__isnull=True, key="tratamiento_mx").versions.get()


def _sign_in_session(
    who: Clinician,
    uid: uuid.UUID,
    key: bytes,
    *,
    name: str = "Ana Prueba",
    consent_uid: uuid.UUID | None = None,
) -> Any:
    """Como el navegador: llena la plantilla, cifra texto + firma y manda el hash del texto."""
    version = _template()
    text = client.fill_consent(version.definition["texto"]["es"], {"paciente": name})
    consent_uid = consent_uid or uuid.uuid4()
    body = client.encrypt_consent(
        key, _key_id(uid), uid, consent_uid, {"texto": text, "nombre": name, "trazo": None}
    )
    body |= {
        "tipo": "tratamiento",
        "plantilla_version": version.pk,
        "texto_sha256": hashlib.sha256(text.encode()).hexdigest(),
    }
    return who.post(f"/api/expedientes/{uid}/consentimientos/{consent_uid}", body)


def _sign_on_paper(who: Clinician, uid: uuid.UUID, key: bytes, attachment: str) -> Any:
    consent_uid = uuid.uuid4()
    body = client.encrypt_consent(key, _key_id(uid), uid, consent_uid, {"nombre": "Ana Prueba"})
    body |= {"tipo": "aviso_privacidad", "adjunto": attachment}
    return who.post(f"/api/expedientes/{uid}/consentimientos/{consent_uid}", body)


def test_sign_in_session_and_hash_matches_the_text_seen(setup: Any) -> None:
    therapist, uid, key = setup
    signed = _sign_in_session(therapist, uid, key)
    assert signed.status_code == 200, signed.content
    assert (signed.json()["tipo"], signed.json()["metodo"]) == ("tratamiento", "sesion")
    listed = therapist.http.get(f"/api/expedientes/{uid}/consentimientos").json()
    assert len(listed) == 1 and listed[0]["revocado"] is None
    opened = client.decrypt_consent(key, uid, uuid.UUID(listed[0]["uid"]), listed[0]["sobre"])
    assert "Ana Prueba" in opened["texto"] and "{{" not in opened["texto"]
    # Puerta de salida: el hash guardado coincide con el texto que vio el paciente.
    assert hashlib.sha256(opened["texto"].encode()).hexdigest() == listed[0]["texto_sha256"]
    assert AuditEvent.objects.filter(action="consentimientos.firmar").count() == 1
    assert AuditEvent.objects.filter(action="consentimientos.ver").count() == 1


def test_session_needs_a_consent_template_of_the_same_type_and_a_hash(setup: Any) -> None:
    therapist, uid, key = setup
    consent_uid = uuid.uuid4()
    body = client.encrypt_consent(key, _key_id(uid), uid, consent_uid, {"texto": "x"})
    note_version = Template.objects.get(key="soap").versions.get().pk
    url = f"/api/expedientes/{uid}/consentimientos/{consent_uid}"
    sha = "0" * 64
    bad = [
        {**body, "tipo": "tratamiento", "plantilla_version": note_version, "texto_sha256": sha},
        {**body, "tipo": "uso_ia", "plantilla_version": _template().pk, "texto_sha256": sha},
        {**body, "tipo": "tratamiento", "plantilla_version": _template().pk},
        {**body, "tipo": "tratamiento"},
    ]
    for each in bad:
        assert therapist.post(url, each).status_code == 400, each
    assert not Consent.unscoped.exists()


def test_paper_consent_links_a_loose_attachment_of_this_record(
    setup: Any, org: Organization, clinician: Any, patient: Any
) -> None:
    therapist, uid, key = setup
    scan = _upload(therapist, uid, key).json()["uid"]
    signed = _sign_on_paper(therapist, uid, key, scan)
    assert signed.status_code == 200, signed.content
    assert (signed.json()["metodo"], signed.json()["adjunto"]) == ("papel", scan)
    # Un archivo de otro expediente, uno archivado o uno que no existe: no.
    other_uid, other_key = _create(therapist, org, [patient("Otra")])
    foreign = _upload(therapist, other_uid, other_key).json()["uid"]
    archived = _upload(therapist, uid, key).json()["uid"]
    assert therapist.post(f"/api/expedientes/{uid}/adjuntos/{archived}/archivar").status_code == 200
    for bad in (foreign, archived, str(uuid.uuid4())):
        assert _sign_on_paper(therapist, uid, key, bad).status_code == 400
    assert Consent.unscoped.count() == 1


def test_signed_consent_is_immutable_through_api_orm_and_sql(setup: Any) -> None:
    therapist, uid, key = setup
    consent_uid = uuid.uuid4()
    assert _sign_in_session(therapist, uid, key, consent_uid=consent_uid).status_code == 200
    again = _sign_in_session(therapist, uid, key, consent_uid=consent_uid)
    assert again.json()["code"] == "consentimiento"
    stored = Consent.unscoped.get()
    with pytest.raises(ValueError, match="no cambia"):
        stored.save()
    with pytest.raises(ValueError, match="no cambia"):
        stored.delete()
    table = Consent._meta.db_table
    for sql in (
        f"UPDATE {table} SET kind = 'uso_ia'",  # noqa: S608
        f"UPDATE {table} SET kind = 'uso_ia', revoked_at = '2026-01-01'",  # noqa: S608
        f"DELETE FROM {table}",  # noqa: S608
    ):
        with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(sql)
    assert Consent.unscoped.get().kind == "tratamiento"


def test_revoke_once_with_date(setup: Any) -> None:
    therapist, uid, key = setup
    consent_uid = _sign_in_session(therapist, uid, key).json()["uid"]
    url = f"/api/expedientes/{uid}/consentimientos/{consent_uid}/revocar"
    revoked = therapist.post(url)
    assert revoked.status_code == 200 and revoked.json()["revocado"] is not None
    assert therapist.post(url).json()["code"] == "revocado"
    table = Consent._meta.db_table
    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(f"UPDATE {table} SET revoked_at = NULL")  # noqa: S608
    assert AuditEvent.objects.filter(action="consentimientos.revocar").count() == 1


def test_trigger_covers_every_column() -> None:
    # Una columna nueva sin agregar a CONSENT_COLUMNS se podría cambiar al revocar.
    columns = {f.column for f in Consent._meta.concrete_fields}
    assert columns == {*CONSENT_COLUMNS, "revoked_at"}


def test_arco_suppression_deletes_consents(org: Organization, clinician: Any, patient: Any) -> None:
    therapist = clinician()
    alone = patient("Sola")
    uid, key = _create(therapist, org, [alone])
    _sign_in_session(therapist, uid, key)
    old = "2015-01-01T00:00:00Z"
    Patient.unscoped.filter(pk=alone.pk).update(blocked_at=old, last_attended_at=old)
    call_command("monali_suprimir_vencidos")
    assert not Record.unscoped.exists() and not Consent.unscoped.exists()


def test_server_never_sees_the_patient_name(setup: Any) -> None:
    therapist, uid, key = setup
    assert _sign_in_session(therapist, uid, key, name=CANARY).status_code == 200
    assert database_contains(CANARY) == []


def test_permissions(setup: Any, clinician: Any) -> None:
    therapist, uid, key = setup
    consent_uid = _sign_in_session(therapist, uid, key).json()["uid"]
    stranger, receptionist = clinician(), clinician(Role.RECEPCIONISTA)
    for who, status in ((stranger, 404), (receptionist, 403)):
        assert who.http.get(f"/api/expedientes/{uid}/consentimientos").status_code == status
        assert who.post(f"/api/expedientes/{uid}/consentimientos/{consent_uid}/revocar").status_code == status
