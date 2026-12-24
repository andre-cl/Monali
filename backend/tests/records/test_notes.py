"""Fase 4b: notas con plantilla, firma inmutable, anexos, tareas y tablero de alertas."""

import hashlib
import uuid
from datetime import date, timedelta
from typing import Any

import pytest
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.crypto import envelope as env
from apps.crypto import services, signing
from apps.crypto.keys import b64d, b64e
from apps.orgs.models import Organization, Role
from apps.patients.models import Patient
from apps.patients.services import full_name
from apps.records import client, notes
from apps.records.models import Attachment, Note, NoteAddendum, PatientTask, Record, RecordPatient
from apps.templates_engine.models import Template
from tests.conftest import database_contains
from tests.records.conftest import Clinician
from tests.records.test_api import _create, _write

pytestmark = pytest.mark.django_db

CANARY = "CANARIO-7731"
SOAP_OK = {"subjetivo": "Duerme mal", "analisis": "Ansiedad", "plan": "TCC", "riesgo_suicida": False}


def _soap() -> Any:
    template = Template.objects.get(organization__isnull=True, key="soap")
    return template, template.versions.get(version=1)


def _key_id(uid: uuid.UUID) -> str:
    latest = services.latest_record_key(uid)
    assert latest is not None
    return latest.key_id


def _save(
    who: Clinician,
    uid: uuid.UUID,
    key: bytes,
    note_uid: uuid.UUID,
    rev: int,
    values: dict[str, Any],
    **kw: Any,
) -> Any:
    template, version = _soap()
    body = client.encrypt_note(
        key,
        _key_id(uid),
        uid,
        note_uid,
        rev,
        version.definition,
        values,
        template_id=template.pk,
        template_version=version.version,
        complete=kw.pop("complete", False),
    )
    return who.post(f"/api/expedientes/{uid}/notas/{note_uid}", {**body, **kw}, "put")


def _sign(
    who: Clinician, uid: uuid.UUID, note_uid: uuid.UUID, rev: int, *, signature: bytes | None = None
) -> Any:
    """Como el navegador: firma con su llave (derivada de su privada) la revisión que tiene a la vista."""
    stored = Note.unscoped.filter(uid=note_uid).first()
    envelope = bytes(stored.env) if stored else b""
    if signature is None:
        attached = Attachment.unscoped.filter(note__uid=note_uid).values_list("uid", "author_signature")
        message = signing.note_message_v2(uid, note_uid, rev, envelope, [(u, s) for u, s in attached])
        signature = signing.sign(who.private, message)
    return who.post(f"/api/expedientes/{uid}/notas/{note_uid}/firmar", {"rev": rev, "firma": b64e(signature)})


@pytest.fixture
def setup(org: Organization, clinician: Any, patient: Any) -> tuple[Clinician, uuid.UUID, bytes]:
    therapist = clinician()
    uid, key = _create(therapist, org, [patient()])
    return therapist, uid, key


def test_draft_autosave_sign_and_read_back(setup: Any, clinician: Any) -> None:
    therapist, uid, key = setup
    note = uuid.uuid4()
    assert _save(therapist, uid, key, note, 1, {"subjetivo": "Borrador"}).json()["rev"] == 1
    assert _save(therapist, uid, key, note, 1, {"subjetivo": "Otra vez"}).json()["code"] == "version"
    assert _save(therapist, uid, key, note, 2, SOAP_OK).status_code == 200
    # Otra persona con acceso no ve mis borradores ni puede editarlos o firmarlos.
    colleague = clinician()
    therapist.post(f"/api/expedientes/{uid}/acceso", _grant(therapist, colleague, uid, key))
    assert colleague.http.get(f"/api/expedientes/{uid}/notas").json() == []
    assert _save(colleague, uid, key, note, 3, SOAP_OK).json()["code"] == "autor"
    assert _sign(colleague, uid, note, 2).json()["code"] == "autor"
    assert _sign(therapist, uid, note, 1).json()["code"] == "version"  # firma lo que tiene a la vista
    assert _sign(therapist, uid, note, 2, signature=b"\x00" * 64).json()["code"] == "firma"  # firma inválida
    assert not Note.unscoped.get(uid=note).signed_at
    signed = _sign(therapist, uid, note, 2).json()
    stored = Note.unscoped.get(uid=note)
    assert signed["firmada"] and signed["sha256"] == hashlib.sha256(bytes(stored.env)).hexdigest()
    # La firma del autor viaja con la nota y cualquiera con su pública de firma la verifica.
    message = signing.note_message_v2(uid, note, 2, bytes(stored.env), [])
    assert signing.verify(b64d(signed["autor_firma_publica"]), message, b64d(signed["firma_autor"]))
    assert b64d(signed["autor_firma_publica"]) == signing.sign_public(therapist.private)
    event = AuditEvent.objects.get(action="notas.firmada")
    assert event.data == {"nota": str(note), "sha256": stored.env_sha256}
    # Ya firmada la ve quien tiene acceso, con su plantilla y versión, y se descifra.
    listed = colleague.http.get(f"/api/expedientes/{uid}/notas").json()
    assert [n["uid"] for n in listed] == [str(note)]
    assert (listed[0]["plantilla"], listed[0]["version_plantilla"]) == (_soap()[0].pk, 1)
    opened = client.decrypt_note(key, uid, note, 2, listed[0]["sobre"])
    assert opened == {"campos": SOAP_OK, "alertas": []}


def _grant(owner: Clinician, other: Clinician, uid: uuid.UUID, key: bytes) -> dict[str, Any]:
    return {"usuario": other.user.pk, "sobre": b64e(env.seal(other.public, _key_id(uid), key))}


def test_signed_note_is_immutable_through_api_orm_and_sql(setup: Any) -> None:
    therapist, uid, key = setup
    note = uuid.uuid4()
    _save(therapist, uid, key, note, 1, SOAP_OK)
    assert _sign(therapist, uid, note, 1).status_code == 200
    # API
    assert _save(therapist, uid, key, note, 2, SOAP_OK).json()["code"] == "firmada"
    assert _sign(therapist, uid, note, 1).json()["code"] == "firmada"
    assert therapist.http.delete(f"/api/expedientes/{uid}/notas/{note}").json()["code"] == "firmada"
    # ORM
    stored = Note.unscoped.get(uid=note)
    stored.rev = 9
    with pytest.raises(ValueError, match="firmada"):
        stored.save()
    with pytest.raises(ValueError, match="firmada"):
        stored.delete()
    # SQL directo (SQLite y PostgreSQL)
    table = Note._meta.db_table
    for sql in (
        f"UPDATE {table} SET rev = 9",  # noqa: S608  # tabla del modelo, sin entrada externa
        f"UPDATE {table} SET signed_at = NULL",  # noqa: S608  # tabla del modelo, sin entrada externa
        f"DELETE FROM {table}",  # noqa: S608  # tabla del modelo, sin entrada externa
    ):
        with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(sql)
    assert Note.unscoped.get(uid=note).rev == 1


def test_drafts_can_be_deleted_by_their_author(setup: Any) -> None:
    therapist, uid, key = setup
    note = uuid.uuid4()
    _save(therapist, uid, key, note, 1, SOAP_OK)
    with connection.cursor() as cursor:  # el trigger solo protege firmadas
        cursor.execute(f"UPDATE {Note._meta.db_table} SET rev = 1")  # noqa: S608
    assert therapist.http.delete(f"/api/expedientes/{uid}/notas/{note}").status_code == 200
    assert not Note.unscoped.exists()
    assert therapist.http.delete(f"/api/expedientes/{uid}/notas/{note}").status_code == 404


def test_note_keeps_its_template_version(setup: Any) -> None:
    """Puerta de salida: cambiar la plantilla no altera notas escritas con la versión anterior."""
    therapist, uid, key = setup
    mine = therapist.post("/api/plantillas", {"fuente": _yaml("Uno")}).json()
    version_1 = Template.objects.get(pk=mine["id"]).versions.get(version=1)
    note = uuid.uuid4()
    body = client.encrypt_note(
        key,
        _key_id(uid),
        uid,
        note,
        1,
        version_1.definition,
        {"motivo": "x"},
        template_id=mine["id"],
        template_version=1,
        complete=True,
    )
    assert therapist.post(f"/api/expedientes/{uid}/notas/{note}", body, "put").status_code == 200
    _sign(therapist, uid, note, 1)
    therapist.post(f"/api/plantillas/{mine['id']}/versiones", {"fuente": _yaml("Dos")})
    listed = therapist.http.get(f"/api/expedientes/{uid}/notas").json()[0]
    assert listed["version_plantilla"] == 1
    shown = therapist.http.get(f"/api/plantillas/{mine['id']}/versiones/{listed['version_plantilla']}").json()
    assert shown["definicion"]["campos"][0]["etiqueta"] == "Uno"
    # Una versión que no existe, o una plantilla de otra organización, se rechaza.
    body["version_plantilla"] = 7
    assert therapist.post(f"/api/expedientes/{uid}/notas/{uuid.uuid4()}", body, "put").status_code == 400


def _yaml(label: str) -> str:
    return f"clave: mia\nnombre: Mía\ncampos:\n  - id: motivo\n    tipo: texto_corto\n    etiqueta: {label}\n"


def test_addenda_only_on_signed_notes_and_insert_only(setup: Any, clinician: Any) -> None:
    therapist, uid, key = setup
    note = uuid.uuid4()
    _save(therapist, uid, key, note, 1, SOAP_OK)
    addendum = client.encrypt_addendum(key, _key_id(uid), uid, note, "Aclaración")
    url = f"/api/expedientes/{uid}/notas/{note}/anexos"
    assert therapist.post(url, addendum).json()["code"] == "borrador"
    _sign(therapist, uid, note, 1)
    assert therapist.post(url, addendum).status_code == 200
    assert therapist.post(url, addendum).json()["code"] == "anexo"  # mismo uid: no se reemplaza
    listed = therapist.http.get(f"/api/expedientes/{uid}/notas").json()[0]["anexos"]
    assert (
        client.decrypt_addendum(key, uid, note, uuid.UUID(listed[0]["uid"]), listed[0]["sobre"])
        == "Aclaración"
    )
    stored = NoteAddendum.unscoped.get()
    with pytest.raises(ValueError, match="solo inserción"):
        stored.save()
    with pytest.raises(ValueError, match="solo inserción"):
        stored.delete()
    table = NoteAddendum._meta.db_table
    for sql in (f"UPDATE {table} SET env = env", f"DELETE FROM {table}"):  # noqa: S608
        with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(sql)
    assert AuditEvent.objects.filter(action="notas.anexo").count() == 1


def test_arco_suppression_still_deletes_signed_notes(org: Organization, clinician: Any, patient: Any) -> None:
    therapist = clinician()
    alone = patient("Sola")
    uid, key = _create(therapist, org, [alone])
    note = uuid.uuid4()
    _save(therapist, uid, key, note, 1, SOAP_OK)
    _sign(therapist, uid, note, 1)
    therapist.post(
        f"/api/expedientes/{uid}/notas/{note}/anexos",
        client.encrypt_addendum(key, _key_id(uid), uid, note, "x"),
    )
    old = "2015-01-01T00:00:00Z"
    Patient.unscoped.filter(pk=alone.pk).update(blocked_at=old, last_attended_at=old)
    call_command("monali_suprimir_vencidos")
    assert not Record.unscoped.exists() and not Note.unscoped.exists() and not NoteAddendum.unscoped.exists()


def test_tasks(setup: Any, org: Organization, patient: Any) -> None:
    therapist, uid, key = setup
    record_patient = RecordPatient.unscoped.get(record__uid=uid).patient_id
    task = uuid.uuid4()
    due = (date.today() + timedelta(days=7)).isoformat()

    def put(rev: int, **meta: Any) -> Any:
        body = client.encrypt_task(key, _key_id(uid), uid, task, rev, "Registro de pensamientos")
        defaults = {"fecha_limite": due, "estado": "pendiente", "enviar_al_paciente": True}
        return therapist.post(f"/api/expedientes/{uid}/tareas/{task}", {**body, **defaults, **meta}, "put")

    assert put(1, paciente=patient("Otro").pk).json()["code"] == "paciente"  # no es de este expediente
    created = put(1, paciente=record_patient).json()
    assert (created["rev"], created["estado"], created["enviar_al_paciente"]) == (1, "pendiente", True)
    assert put(1).json()["code"] == "version"
    assert put(2, estado="hecha", paciente=record_patient).json()["estado"] == "hecha"  # PUT reemplaza todo
    listed = therapist.http.get(f"/api/expedientes/{uid}/tareas").json()
    assert client.decrypt_task(key, uid, task, 2, listed[0]["sobre"]) == "Registro de pensamientos"
    assert listed[0]["paciente"] == record_patient
    assert PatientTask.unscoped.get().status == "hecha"
    assert AuditEvent.objects.filter(action="tareas.guardar").count() == 2


def test_next_session_note_is_a_versioned_section(setup: Any) -> None:
    therapist, uid, key = setup
    assert _write(therapist, uid, key, "siguiente_sesion", 1, {"texto": "Revisar tarea"}).json() == {
        "version": 1
    }


def test_dashboard_shows_alerts_drafts_and_overdue_tasks(
    org: Organization, setup: Any, clinician: Any, patient: Any
) -> None:
    """Puerta de salida: un campo con alerta activada aparece en el tablero."""
    therapist, uid, key = setup
    risky, draft = uuid.uuid4(), uuid.uuid4()
    body = _save(therapist, uid, key, risky, 1, {**SOAP_OK, "riesgo_suicida": True}).json()
    assert body["con_alerta"] is True
    _sign(therapist, uid, risky, 1)
    _save(therapist, uid, key, draft, 1, {"subjetivo": "a medias"})
    late = client.encrypt_task(key, _key_id(uid), uid, uuid.uuid4(), 1, "x")
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    therapist.post(
        f"/api/expedientes/{uid}/tareas/{uuid.uuid4()}",
        {**late, "fecha_limite": yesterday, "estado": "pendiente", "enviar_al_paciente": False},
        "put",
    )
    board = therapist.http.get("/api/tablero").json()
    assert [(a["expediente"], a["nota"]) for a in board["alertas"]] == [(str(uid), str(risky))]
    assert [d["nota"] for d in board["borradores"]] == [str(draft)]
    assert len(board["tareas_vencidas"]) == 1
    # Cada elemento lleva el nombre del paciente (el servidor lo descifra, como en la agenda).
    assert {x["paciente_nombre"] for k in ("alertas", "borradores", "tareas_vencidas") for x in board[k]} == {
        "Ana Prueba"
    }
    # El servidor solo sabe que hay alerta; cuál, va cifrado.
    stored = Note.unscoped.get(uid=risky)
    opened = client.decrypt_note(key, uid, risky, 1, b64e(bytes(stored.env)))
    assert opened["alertas"] == ["riesgo_suicida"]
    # Una nota firmada después sin riesgo apaga la alerta del expediente.
    calm = uuid.uuid4()
    _save(therapist, uid, key, calm, 1, SOAP_OK)
    _sign(therapist, uid, calm, 1)
    assert therapist.http.get("/api/tablero").json()["alertas"] == []
    # Quien no tiene entrega no ve nada; la recepcionista recibe 403.
    assert clinician().http.get("/api/tablero").json() == {
        "alertas": [],
        "borradores": [],
        "borradores_total": 0,
        "tareas_vencidas": [],
    }
    assert clinician(Role.RECEPCIONISTA).http.get("/api/tablero").status_code == 403


def test_dashboard_decrypts_only_the_names_it_shows(
    org: Organization, setup: Any, patient: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Prueba de carga (14d): con 5,000 expedientes, descifrar todos los nombres tardaba ~0.6 s."""
    therapist, uid, key = setup
    _create(therapist, org, [patient()])  # otro expediente, sin nada pendiente
    _save(therapist, uid, key, uuid.uuid4(), 1, {"subjetivo": "a medias"})
    decrypted: list[int] = []

    def spy(p: Patient) -> str:
        decrypted.append(p.pk)
        return full_name(p)

    monkeypatch.setattr("apps.records.notes.full_name", spy)
    board = therapist.http.get("/api/tablero").json()
    assert [d["paciente_nombre"] for d in board["borradores"]] == ["Ana Prueba"]
    assert len(decrypted) == 1


def test_dashboard_shows_only_the_newest_drafts_and_their_total(
    setup: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Prueba de carga (14d): con 10,000 borradores, el tablero los mandaba todos con su nombre."""
    therapist, uid, key = setup
    monkeypatch.setattr(notes, "DRAFTS_SHOWN", 2)
    drafts = [uuid.uuid4() for _ in range(3)]
    for days, draft in enumerate(drafts):
        _save(therapist, uid, key, draft, 1, {"subjetivo": "a medias"})
        Note.unscoped.filter(uid=draft).update(updated_at=timezone.now() - timedelta(days=days))
    board = therapist.http.get("/api/tablero").json()
    assert [d["nota"] for d in board["borradores"]] == [str(drafts[0]), str(drafts[1])]
    assert board["borradores_total"] == 3
    event = AuditEvent.objects.filter(action="tablero.ver").latest("id")
    assert event.data["borradores"] == 3


def _note_plans(fn: Any, where: str = "") -> list[str]:
    """El plan de SQLite de cada consulta a las notas que hace `fn` (con `where` en su SQL).
    Con los mismos parámetros enlazados que Django: con literales el plan puede ser otro."""
    queries: list[tuple[str, Any]] = []

    def capture(execute: Any, sql: str, params: Any, many: bool, context: Any) -> Any:
        queries.append((sql, params))
        return execute(sql, params, many, context)

    with connection.execute_wrapper(capture):
        fn()
    plans = []
    with connection.cursor() as cursor:
        for sql, params in queries:
            if sql.startswith("SELECT") and '"records_note"' in sql and where in sql:
                cursor.execute("EXPLAIN QUERY PLAN " + sql, params)
                plans.append(" | ".join(row[3] for row in cursor.fetchall()))
    return plans


@pytest.fixture
def sqlite_plans() -> None:
    # PostgreSQL decide el plan por estadísticas: con tablas de prueba casi vacías siempre recorre.
    if connection.vendor != "sqlite":
        pytest.skip("el plan de consultas se revisa en SQLite")


@pytest.mark.usefixtures("sqlite_plans")
def test_dashboard_alerts_use_the_signed_notes_index(setup: Any) -> None:
    """Prueba de carga (14d): la última firmada de cada expediente recorría todas sus notas (~45 ms)."""
    therapist, uid, key = setup
    note = uuid.uuid4()
    _save(therapist, uid, key, note, 1, SOAP_OK)
    _sign(therapist, uid, note, 1)
    plans = _note_plans(lambda: therapist.http.get("/api/tablero"))
    assert any("records_note_firmadas_idx" in p for p in plans), plans


@pytest.mark.usefixtures("sqlite_plans")
def test_dashboard_drafts_use_the_drafts_index(setup: Any) -> None:
    """Prueba de carga (14d): buscar mis borradores recorría todas mis notas (~30 ms con 125,000)."""
    therapist, uid, key = setup
    _save(therapist, uid, key, uuid.uuid4(), 1, {"subjetivo": "a medias"})
    plans = _note_plans(lambda: therapist.http.get("/api/tablero"))
    assert any("records_note_borradores_idx" in p for p in plans), plans


@pytest.mark.usefixtures("sqlite_plans")
def test_my_drafts_use_their_index(setup: Any) -> None:
    """Prueba de carga (14d): mis borradores del tablero no recorren todas mis notas."""
    therapist, uid, key = setup
    _save(therapist, uid, key, uuid.uuid4(), 1, {"subjetivo": "a medias"})
    # Con los dos índices de autor, SQLite no los confunde aunque no tenga estadísticas.
    plans = _note_plans(lambda: therapist.http.get("/api/tablero"))
    assert any("records_note_borradores_idx" in p for p in plans), plans


@pytest.mark.usefixtures("sqlite_plans")
def test_timeline_does_not_walk_all_my_notes(setup: Any) -> None:
    """Prueba de carga (14d): con un índice por autor, SQLite resolvía «o las escribí yo» con él y
    recorría mis 125,000 notas (~190 ms) en vez de las 25 del expediente."""
    therapist, uid, key = setup
    _save(therapist, uid, key, uuid.uuid4(), 1, {"subjetivo": "a medias"})
    plans = _note_plans(lambda: therapist.http.get(f"/api/expedientes/{uid}/notas"))
    assert plans and not any("(author_id=?)" in p for p in plans), plans


def test_canary_in_note_addendum_and_task_never_reaches_the_database(setup: Any) -> None:
    therapist, uid, key = setup
    note = uuid.uuid4()
    written = [_save(therapist, uid, key, note, 1, {**SOAP_OK, "plan": CANARY})]
    written.append(_sign(therapist, uid, note, 1))
    addendum = client.encrypt_addendum(key, _key_id(uid), uid, note, CANARY)
    written.append(therapist.post(f"/api/expedientes/{uid}/notas/{note}/anexos", addendum))
    task = client.encrypt_task(key, _key_id(uid), uid, uuid.uuid4(), 1, CANARY)
    written.append(
        therapist.post(
            f"/api/expedientes/{uid}/tareas/{uuid.uuid4()}",
            {**task, "fecha_limite": None, "estado": "pendiente", "enviar_al_paciente": False},
            "put",
        )
    )
    assert [r.status_code for r in written] == [200, 200, 200, 200]
    assert Note.unscoped.exists() and NoteAddendum.unscoped.exists() and PatientTask.unscoped.exists()
    assert database_contains(CANARY) == []


def test_bad_envelopes_are_rejected(setup: Any) -> None:
    therapist, uid, key = setup
    note = uuid.uuid4()
    template, _version = _soap()
    base = {"rev": 1, "plantilla": template.pk, "version_plantilla": 1, "con_alerta": False}
    url = f"/api/expedientes/{uid}/notas/{note}"
    assert therapist.post(url, {**base, "sobre": "no-es-base64!"}, "put").status_code == 400
    sealed = client.encrypt_section(key, "rec:otro:1", uid, "historia", 1, {})["sobre"]
    assert therapist.post(url, {**base, "sobre": sealed}, "put").json()["code"] == "llave_vieja"


def test_uids_belong_to_one_record_and_missing_notes_are_404(
    org: Organization, setup: Any, patient: Any
) -> None:
    therapist, uid, key = setup
    other_uid, other_key = _create(therapist, org, [patient("Otra")])
    note, task = uuid.uuid4(), uuid.uuid4()
    _save(therapist, uid, key, note, 1, SOAP_OK)
    assert _save(therapist, other_uid, other_key, note, 1, SOAP_OK).json()["code"] == "version"
    task_body = {"fecha_limite": None, "estado": "pendiente", "enviar_al_paciente": False}
    for target, target_key, status in ((uid, key, 200), (other_uid, other_key, 409)):
        body = client.encrypt_task(target_key, _key_id(target), target, task, 1, "x")
        assert (
            therapist.post(
                f"/api/expedientes/{target}/tareas/{task}", {**body, **task_body}, "put"
            ).status_code
            == status
        )
    missing = uuid.uuid4()
    assert _sign(therapist, uid, missing, 1).status_code == 404
    addendum = client.encrypt_addendum(key, _key_id(uid), uid, missing, "x")
    assert therapist.post(f"/api/expedientes/{uid}/notas/{missing}/anexos", addendum).status_code == 404


def test_record_list_counts_the_notes_each_person_sees(setup: Any, clinician: Any) -> None:
    """Para distinguir expedientes del mismo paciente: las notas que ve cada quien (firmadas y suyas)."""
    therapist, uid, key = setup
    signed, draft = uuid.uuid4(), uuid.uuid4()
    _save(therapist, uid, key, signed, 1, SOAP_OK)
    _sign(therapist, uid, signed, 1)
    _save(therapist, uid, key, draft, 1, {"subjetivo": "Borrador"})
    patient_id = RecordPatient.unscoped.get(record__uid=uid).patient_id
    assert [r["notas"] for r in therapist.http.get(f"/api/expedientes?paciente={patient_id}").json()] == [2]
    colleague = clinician()
    therapist.post(f"/api/expedientes/{uid}/acceso", _grant(therapist, colleague, uid, key))
    # El colega no ve el borrador ajeno.
    assert [r["notas"] for r in colleague.http.get("/api/expedientes").json()] == [1]


def test_signing_a_note_is_the_patients_last_attention(setup: Any) -> None:
    """La conservación (NOM-004) corre desde la última atención: firmar una nota la registra."""
    therapist, uid, key = setup
    patient_id = RecordPatient.unscoped.get(record__uid=uid).patient_id
    assert Patient.unscoped.get(pk=patient_id).last_attended_at is None
    note = uuid.uuid4()
    _save(therapist, uid, key, note, 1, SOAP_OK)
    assert Patient.unscoped.get(pk=patient_id).last_attended_at is None  # un borrador no es atención
    signed_at = _sign(therapist, uid, note, 1).json()["fecha_firma"]
    attended = Patient.unscoped.get(pk=patient_id).last_attended_at
    assert attended is not None and attended.isoformat().startswith(signed_at[:19])


def test_removing_the_example_patient_deletes_its_signed_notes(
    org: Organization, clinician: Any, patient: Any
) -> None:
    therapist = clinician()
    example = Patient.unscoped.get(pk=therapist.post("/api/pacientes/ejemplo").json()["id"])
    uid, key = _create(therapist, org, [example])
    note = uuid.uuid4()
    _save(therapist, uid, key, note, 1, SOAP_OK)
    _sign(therapist, uid, note, 1)
    therapist.post(
        f"/api/expedientes/{uid}/notas/{note}/anexos",
        client.encrypt_addendum(key, _key_id(uid), uid, note, "x"),
    )
    real_uid, _real_key = _create(therapist, org, [patient("Real")])
    assert therapist.post("/api/pacientes/ejemplo", method="delete").status_code == 200
    assert list(Record.unscoped.values_list("uid", flat=True)) == [real_uid]
    assert not Note.unscoped.exists() and not NoteAddendum.unscoped.exists()


@pytest.fixture
def avisos(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """Espía del aviso de tarea: la cola ya tiene sus pruebas en tests/notifications."""
    calls: list[tuple[str, str]] = []

    def spy(org: Any, evento: str, contacto: Any, *, ref: str = "") -> None:
        calls.append((evento, ref))

    monkeypatch.setattr(notes, "notify", spy)
    return calls


def test_enviar_al_paciente_avisa_una_vez_y_sin_el_contenido(
    setup: Any, avisos: list[tuple[str, str]]
) -> None:
    therapist, uid, key = setup
    paciente = RecordPatient.unscoped.get(record__uid=uid).patient_id
    task = uuid.uuid4()

    def put(rev: int, enviar: bool) -> Any:
        body = client.encrypt_task(key, _key_id(uid), uid, task, rev, "Registro de pensamientos")
        meta = {"estado": "pendiente", "enviar_al_paciente": enviar, "paciente": paciente}
        return therapist.post(f"/api/expedientes/{uid}/tareas/{task}", {**body, **meta}, "put")

    put(1, enviar=True)
    put(2, enviar=True)  # editar sin cambiar el envío no vuelve a avisar
    assert avisos == [("tarea_asignada", str(task))]
    assert database_contains("Registro de pensamientos") == []


def test_sin_envio_al_paciente_no_hay_aviso(setup: Any, avisos: list[tuple[str, str]]) -> None:
    therapist, uid, key = setup
    paciente = RecordPatient.unscoped.get(record__uid=uid).patient_id
    task = uuid.uuid4()
    body = client.encrypt_task(key, _key_id(uid), uid, task, 1, "Registro de pensamientos")
    meta = {"estado": "pendiente", "enviar_al_paciente": False, "paciente": paciente}
    therapist.post(f"/api/expedientes/{uid}/tareas/{task}", {**body, **meta}, "put")
    assert avisos == []
