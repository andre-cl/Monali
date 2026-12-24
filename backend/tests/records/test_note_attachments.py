"""Fase 9a: adjuntos en borradores de nota y en anexos. Una nota firmada no gana ni pierde adjuntos."""

import uuid
from pathlib import Path
from typing import Any

import pytest
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.test import override_settings

from apps.audit.models import AuditEvent
from apps.crypto import envelope as env
from apps.crypto import signing
from apps.crypto.keys import b64d, b64e
from apps.orgs.models import Organization, Role
from apps.patients.models import Patient
from apps.records import client
from apps.records.models import Attachment, Note
from tests.conftest import database_contains
from tests.records.conftest import Clinician
from tests.records.test_api import PDF, _create, _file
from tests.records.test_notes import SOAP_OK, _grant, _key_id, _save, _sign

pytestmark = pytest.mark.django_db

CANARY = "CANARIO-7731"


@pytest.fixture(autouse=True)
def _volume(tmp_path: Path) -> Any:
    with override_settings(ADJUNTOS_DIR=str(tmp_path)):
        yield tmp_path


@pytest.fixture
def setup(org: Organization, clinician: Any, patient: Any) -> tuple[Clinician, uuid.UUID, bytes]:
    therapist = clinician()
    uid, key = _create(therapist, org, [patient()])
    return therapist, uid, key


def _upload(
    who: Clinician,
    uid: uuid.UUID,
    key: bytes,
    note: uuid.UUID | None = None,
    addendum: uuid.UUID | None = None,
    *,
    name: str = "informe.pdf",
    form: dict[str, str] | None = None,
) -> Any:
    """Como el navegador: cifra con el contexto de su nota (o anexo) y sube."""
    parent = client.note_parent(note, addendum) if note else None
    parts = client.encrypt_attachment(key, _key_id(uid), uid, name, PDF, parent=parent)
    data: dict[str, Any] = {
        "adjunto_uid": parts["uid"],
        "meta": parts["meta"],
        "archivo": _file(parts["archivo"]),
        "firma": client.sign_attachment(who.private, uid, parts, note, addendum),
    }
    if note:
        data["nota"] = str(note)
    if addendum:
        data["anexo"] = str(addendum)
    data.update(form or {})
    return who.http.post(f"/api/expedientes/{uid}/adjuntos", data)


def _addendum(who: Clinician, uid: uuid.UUID, key: bytes, note: uuid.UUID) -> uuid.UUID:
    body = client.encrypt_addendum(key, _key_id(uid), uid, note, "Aclaración")
    assert who.post(f"/api/expedientes/{uid}/notas/{note}/anexos", body).status_code == 200
    return uuid.UUID(body["uid"])


def _archive(who: Clinician, uid: uuid.UUID, attachment: str) -> Any:
    return who.post(f"/api/expedientes/{uid}/adjuntos/{attachment}/archivar")


def test_draft_gets_attachments_and_they_travel_with_the_note(setup: Any) -> None:
    therapist, uid, key = setup
    note = uuid.uuid4()
    _save(therapist, uid, key, note, 1, SOAP_OK)
    response = _upload(therapist, uid, key, note)
    assert response.status_code == 200
    attachment = response.json()["uid"]
    listed = therapist.http.get(f"/api/expedientes/{uid}/notas").json()[0]
    assert [a["uid"] for a in listed["adjuntos"]] == [attachment]
    detail = therapist.http.get(f"/api/expedientes/{uid}").json()["adjuntos"]
    assert (detail[0]["nota"], detail[0]["anexo"], detail[0]["archivado"]) == (str(note), None, None)
    # El sobre está atado a SU nota: con el contexto de otra nota (o sin nota) no abre.
    downloaded = therapist.http.get(f"/api/expedientes/{uid}/adjuntos/{attachment}")
    assert "no-store" in downloaded["Cache-Control"]  # ni cifrado se queda en la caché (fase 13g)
    content = b"".join(downloaded.streaming_content)
    att = uuid.UUID(attachment)
    own = client.attachment_context(uid, att, "contenido", client.note_parent(note))
    assert env.decrypt(key, content, own) == PDF
    for wrong in (None, client.note_parent(uuid.uuid4())):
        with pytest.raises(env.CryptoError):
            env.decrypt(key, content, client.attachment_context(uid, att, "contenido", wrong))
    events = {e.action: e.data for e in AuditEvent.objects.filter(action__startswith="expedientes.adjunto")}
    assert events["expedientes.adjunto"] == {"adjunto": attachment, "nota": str(note)}
    assert events["expedientes.adjunto_descarga"] == {"adjunto": attachment, "nota": str(note)}


def test_signed_note_takes_no_new_attachments_but_its_addenda_do(setup: Any) -> None:
    """Puerta de salida de la fase 9: a una nota firmada no se le agrega ni quita adjunto; a un anexo sí."""
    therapist, uid, key = setup
    note = uuid.uuid4()
    _save(therapist, uid, key, note, 1, SOAP_OK)
    before = _upload(therapist, uid, key, note).json()["uid"]
    _sign(therapist, uid, note, 1)
    response = _upload(therapist, uid, key, note)
    assert (response.status_code, response.json()["code"]) == (409, "firmada")
    assert _archive(therapist, uid, before).json()["code"] == "firmada"
    addendum = _addendum(therapist, uid, key, note)
    on_addendum = _upload(therapist, uid, key, note, addendum)
    assert on_addendum.status_code == 200
    assert _archive(therapist, uid, on_addendum.json()["uid"]).status_code == 200
    listed = therapist.http.get(f"/api/expedientes/{uid}/notas").json()[0]
    assert [a["uid"] for a in listed["adjuntos"]] == [before]
    shown = listed["anexos"][0]["adjuntos"][0]
    assert shown["uid"] == on_addendum.json()["uid"] and shown["archivado"]
    assert AuditEvent.objects.filter(action="expedientes.adjunto_archivar").count() == 1


def test_signed_note_attachments_are_immutable_through_orm_and_sql(setup: Any) -> None:
    therapist, uid, key = setup
    note = uuid.uuid4()
    _save(therapist, uid, key, note, 1, SOAP_OK)
    _upload(therapist, uid, key, note)
    _sign(therapist, uid, note, 1)
    stored = Attachment.unscoped.get()
    stored.size = 1
    with pytest.raises(ValueError, match="firmada"):
        stored.save()
    with pytest.raises(ValueError, match="firmada"):
        stored.delete()
    fresh = Attachment(
        organization_id=stored.organization_id,
        record_id=stored.record_id,
        note_id=stored.note_id,
        path="x",
        meta_env=b"x",
        size=1,
        author_id=stored.author_id,
    )
    with pytest.raises(ValueError, match="firmada"):
        fresh.save()
    table = Attachment._meta.db_table
    for sql in (
        f"UPDATE {table} SET archived_at = CURRENT_TIMESTAMP",  # noqa: S608  # tabla del modelo
        f"UPDATE {table} SET note_id = NULL",  # noqa: S608  # tabla del modelo
        f"DELETE FROM {table}",  # noqa: S608  # tabla del modelo
        f"INSERT INTO {table} (uid, organization_id, record_id, note_id, path, meta_env, size, "  # noqa: S608
        f"author_id, created_at) SELECT '{uuid.uuid4().hex}', organization_id, record_id, note_id, "
        f"'y', meta_env, size, author_id, created_at FROM {table}",
    ):
        with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(sql)
    assert Attachment.unscoped.count() == 1 and Attachment.unscoped.get().archived_at is None


def test_upload_needs_the_uploaders_signature(setup: Any, clinician: Any, _volume: Path) -> None:
    """Cada adjunto lleva la firma Ed25519 de quien lo sube: dueño, nombre y contenido."""
    therapist, uid, key = setup
    note = uuid.uuid4()
    _save(therapist, uid, key, note, 1, SOAP_OK)
    assert _upload(therapist, uid, key, note, form={"firma": b64e(b"\x00" * 64)}).json()["code"] == "firma"
    # Firmado para otra nota (o suelto): no vale para esta.
    parts = client.encrypt_attachment(key, _key_id(uid), uid, "a.pdf", PDF, parent=client.note_parent(note))
    loose = client.sign_attachment(therapist.private, uid, parts)
    form = {"adjunto_uid": parts["uid"], "meta": parts["meta"], "archivo": _file(parts["archivo"])}
    sent = therapist.http.post(
        f"/api/expedientes/{uid}/adjuntos", {**form, "nota": str(note), "firma": loose}
    )
    assert sent.json()["code"] == "firma"
    # Firmado por otra persona: tampoco.
    other = clinician()
    by_other = client.sign_attachment(other.private, uid, parts, note)
    form["archivo"] = _file(parts["archivo"])
    sent = therapist.http.post(
        f"/api/expedientes/{uid}/adjuntos", {**form, "nota": str(note), "firma": by_other}
    )
    assert sent.json()["code"] == "firma"
    assert not Attachment.unscoped.exists()
    # Bien firmado: la firma viaja con el adjunto y se verifica con la pública del autor.
    assert _upload(therapist, uid, key, note).status_code == 200
    shown = therapist.http.get(f"/api/expedientes/{uid}/notas").json()[0]["adjuntos"][0]
    stored = Attachment.unscoped.get()
    content = (_volume / stored.path).read_bytes()
    message = signing.attachment_message(uid, note, None, stored.uid, bytes(stored.meta_env), content)
    assert shown["autor"] == therapist.user.pk
    assert signing.verify(b64d(shown["autor_firma_publica"]), message, b64d(shown["firma"]))


def test_note_signature_covers_its_attachments(setup: Any) -> None:
    """Quitar un adjunto de una nota firmada rompe la firma de la nota."""
    therapist, uid, key = setup
    note = uuid.uuid4()
    _save(therapist, uid, key, note, 1, SOAP_OK)
    _upload(therapist, uid, key, note)
    _upload(therapist, uid, key, note)
    stored = Note.unscoped.get(uid=note)
    # Firmar sin contar los adjuntos (formato v1) ya no se acepta.
    v1 = signing.sign(therapist.private, signing.note_message(uid, note, 1, bytes(stored.env)))
    assert _sign(therapist, uid, note, 1, signature=v1).json()["code"] == "firma"
    signed = _sign(therapist, uid, note, 1).json()
    listed = [(uuid.UUID(a["uid"]), b64d(a["firma"])) for a in signed["adjuntos"]]
    public, signature = b64d(signed["autor_firma_publica"]), b64d(signed["firma_autor"])
    assert signing.verify(public, signing.note_message_v2(uid, note, 1, bytes(stored.env), listed), signature)
    tampered = signing.note_message_v2(uid, note, 1, bytes(stored.env), listed[1:])
    assert not signing.verify(public, tampered, signature)


def test_record_and_draft_attachments_can_still_be_changed_by_sql(setup: Any) -> None:
    """El trigger solo protege lo de notas firmadas."""
    therapist, uid, key = setup
    note = uuid.uuid4()
    _save(therapist, uid, key, note, 1, SOAP_OK)
    _upload(therapist, uid, key, note)
    _upload(therapist, uid, key)
    with connection.cursor() as cursor:
        cursor.execute(f"UPDATE {Attachment._meta.db_table} SET archived_at = CURRENT_TIMESTAMP")  # noqa: S608
    assert Attachment.unscoped.filter(archived_at__isnull=False).count() == 2


def test_who_can_attach_and_where(setup: Any, org: Organization, clinician: Any, patient: Any) -> None:
    therapist, uid, key = setup
    note = uuid.uuid4()
    _save(therapist, uid, key, note, 1, SOAP_OK)
    # Una nota que no existe, o de otro expediente: 404.
    assert _upload(therapist, uid, key, uuid.uuid4()).status_code == 404
    other_uid, other_key = _create(therapist, org, [patient("Otra")])
    other_note = uuid.uuid4()
    _save(therapist, other_uid, other_key, other_note, 1, SOAP_OK)
    assert _upload(therapist, uid, key, other_note).status_code == 404
    # Un anexo de otra nota: 404.
    _sign(therapist, other_uid, other_note, 1)
    foreign = _addendum(therapist, other_uid, other_key, other_note)
    _sign(therapist, uid, note, 1)
    assert _upload(therapist, uid, key, note, foreign).status_code == 404
    # Un anexo sin su nota no se acepta.
    mine = _addendum(therapist, uid, key, note)
    assert _upload(therapist, uid, key, form={"anexo": str(mine)}).status_code == 400
    # El borrador de otra persona: 403 al subir y al archivar.
    colleague = clinician()
    draft = uuid.uuid4()
    _save(therapist, uid, key, draft, 1, SOAP_OK)
    attached = _upload(therapist, uid, key, draft).json()["uid"]
    therapist.post(f"/api/expedientes/{uid}/acceso", _grant(therapist, colleague, uid, key))
    assert _upload(colleague, uid, key, draft).json()["code"] == "autor"
    assert _archive(colleague, uid, attached).json()["code"] == "autor"
    # A un anexo sí puede adjuntar cualquiera con acceso.
    assert _upload(colleague, uid, key, note, mine).status_code == 200
    # Archivar dos veces: 409; uno que no existe: 404.
    assert _archive(therapist, uid, attached).status_code == 200
    assert _archive(therapist, uid, attached).json()["code"] == "archivado"
    assert _archive(therapist, uid, str(uuid.uuid4())).status_code == 404
    # La recepcionista no entra a la capa clínica.
    receptionist = clinician(Role.RECEPCIONISTA)
    assert _upload(receptionist, uid, key, draft).status_code == 403
    assert _archive(receptionist, uid, attached).status_code == 403


def test_record_attachments_can_be_archived(setup: Any) -> None:
    therapist, uid, key = setup
    loose = _upload(therapist, uid, key).json()["uid"]
    assert _archive(therapist, uid, loose).status_code == 200
    shown = therapist.http.get(f"/api/expedientes/{uid}").json()["adjuntos"][0]
    assert shown["archivado"] and shown["nota"] is None
    # Archivado no es borrado: se sigue descargando.
    assert therapist.http.get(f"/api/expedientes/{uid}/adjuntos/{loose}").status_code == 200


def test_deleting_a_draft_deletes_its_attachments_and_files(
    setup: Any, _volume: Path, django_capture_on_commit_callbacks: Any
) -> None:
    therapist, uid, key = setup
    note = uuid.uuid4()
    _save(therapist, uid, key, note, 1, SOAP_OK)
    _upload(therapist, uid, key, note)
    assert any(_volume.rglob("*.bin"))
    with django_capture_on_commit_callbacks(execute=True):  # el archivo se borra en on_commit
        assert therapist.http.delete(f"/api/expedientes/{uid}/notas/{note}").status_code == 200
    assert not Attachment.unscoped.exists() and not any(_volume.rglob("*.bin"))


def test_arco_suppression_deletes_signed_note_attachments(
    org: Organization, clinician: Any, patient: Any
) -> None:
    therapist = clinician()
    alone = patient("Sola")
    uid, key = _create(therapist, org, [alone])
    note = uuid.uuid4()
    _save(therapist, uid, key, note, 1, SOAP_OK)
    _upload(therapist, uid, key, note)
    _sign(therapist, uid, note, 1)
    _upload(therapist, uid, key, note, _addendum(therapist, uid, key, note))
    old = "2015-01-01T00:00:00Z"
    Patient.unscoped.filter(pk=alone.pk).update(blocked_at=old, last_attended_at=old)
    call_command("monali_suprimir_vencidos")
    assert not Attachment.unscoped.exists() and not Note.unscoped.exists()


def test_canary_in_a_note_attachment(setup: Any, _volume: Path) -> None:
    therapist, uid, key = setup
    note = uuid.uuid4()
    _save(therapist, uid, key, note, 1, SOAP_OK)
    assert _upload(therapist, uid, key, note, name=f"{CANARY}.pdf").status_code == 200
    assert not database_contains(CANARY)
    assert not any(CANARY.encode() in f.read_bytes() for f in _volume.rglob("*") if f.is_file())
