"""/api/mi-dia: mis citas de hoy, lo que necesita atención y los expedientes de cada paciente."""

import uuid
from collections.abc import Callable
from datetime import datetime, time
from zoneinfo import ZoneInfo

import pytest
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.crypto import keys, services
from apps.orgs.models import Role
from apps.records import client
from apps.scheduling.models import AvailabilityException
from apps.scheduling.services import book
from apps.templates_engine.models import Template
from tests.conftest import make_bundle, post
from tests.records.test_notes import _note_plans, sqlite_plans  # noqa: F401
from tests.scheduling.conftest import Agenda, book_kwargs, local

pytestmark = pytest.mark.django_db


def _today_at(agenda: Agenda, hour: int) -> datetime:
    tz = ZoneInfo(agenda.org.time_zone)
    return datetime.combine(datetime.now(tz).date(), time(hour), tz)


def _open_today(agenda: Agenda, therapist: User) -> None:
    AvailabilityException.unscoped.create(
        organization=agenda.org,
        therapist=therapist,
        start=_today_at(agenda, 0),
        end=_today_at(agenda, 23),
        kind="extra",
    )


def _write_note(me: Client, record_uid: uuid.UUID, key: bytes) -> uuid.UUID:
    template = Template.objects.get(organization__isnull=True, key="soap")
    latest = services.latest_record_key(record_uid)
    assert latest is not None
    note = uuid.uuid4()
    body = client.encrypt_note(
        key,
        latest.key_id,
        record_uid,
        note,
        1,
        template.versions.get(version=1).definition,
        {"subjetivo": "a medias"},
        template_id=template.pk,
        template_version=1,
        complete=False,
    )
    assert post(me, f"/api/expedientes/{record_uid}/notas/{note}", body, "put").status_code == 200
    return note


def test_my_day(agenda: Agenda, login_as: Callable[[User], Client], make_member: Callable[..., User]) -> None:
    therapist = agenda.therapists[0]
    _open_today(agenda, therapist)
    _open_today(agenda, agenda.therapists[1])
    bundle, _recovery = make_bundle()
    services.register_user_keys(therapist, bundle)
    services.grant_org_key(agenda.org, therapist)
    agenda.org.patient_ownership = "therapist"  # expediente sin copia de organización: más simple
    agenda.org.save()
    me = login_as(therapist)
    public = keys.b64d(bundle["publica"])
    record_key = keys.random_key()
    body = client.new_record(record_key, {therapist.pk: public})
    record = post(me, "/api/expedientes", {"pacientes": [agenda.patient.pk], **body})
    assert record.status_code == 200, record.content
    mine = book(agenda.org, **book_kwargs(agenda, start=_today_at(agenda, 10)))
    book(
        agenda.org,
        **book_kwargs(
            agenda, therapist=agenda.therapists[1], room=agenda.rooms[1], start=_today_at(agenda, 12)
        ),
    )
    day = me.get("/api/mi-dia").json()
    assert [c["uid"] for c in day["citas"]] == [str(mine.uid)]
    assert day["citas"][0]["expedientes"] == [body["record_uid"]]
    assert day["citas"][0]["nota"] is None
    # Mi nota de hoy en ese expediente es «la nota de esa sesión» (no hay liga nota↔cita).
    note = _write_note(me, uuid.UUID(body["record_uid"]), record_key)
    day = me.get("/api/mi-dia").json()
    assert day["citas"][0]["nota"] == {"uid": str(note), "expediente": body["record_uid"], "firmada": False}
    assert set(day) == {"citas", "alertas", "borradores", "borradores_total", "tareas_vencidas"}
    # La recepcionista ve todas las citas de hoy y nada clínico.
    reception = login_as(make_member(agenda.org, Role.RECEPCIONISTA)).get("/api/mi-dia").json()
    assert len(reception["citas"]) == 2 and set(reception) == {"citas"}
    assert "expedientes" not in reception["citas"][0]
    assert login_as(make_member(agenda.org, Role.AUDITOR)).get("/api/mi-dia").status_code == 403


def test_my_day_shows_the_test_of_the_appointment_and_its_result(
    agenda: Agenda, login_as: Callable[[User], Client]
) -> None:
    """Fase 8d: Mi día sabe, sin descifrar nada, qué prueba toca y si ya se aplicó."""
    from apps.assessments.models import Result
    from apps.records.models import Record

    therapist = agenda.therapists[0]
    _open_today(agenda, therapist)
    bundle, _recovery = make_bundle()
    services.register_user_keys(therapist, bundle)
    services.grant_org_key(agenda.org, therapist)
    agenda.org.patient_ownership = "therapist"
    agenda.org.save()
    me = login_as(therapist)
    body = client.new_record(keys.random_key(), {therapist.pk: keys.b64d(bundle["publica"])})
    assert post(me, "/api/expedientes", {"pacientes": [agenda.patient.pk], **body}).status_code == 200
    phq9 = Template.objects.get(key="phq9")
    agenda.type.assessment = phq9
    agenda.type.save()
    appt = book(agenda.org, **book_kwargs(agenda, start=_today_at(agenda, 10)))
    cita = me.get("/api/mi-dia").json()["citas"][0]
    assert (cita["prueba"], cita["resultado"]) == ({"id": phq9.pk, "version": 1}, None)
    result = Result.unscoped.create(
        organization=agenda.org,
        uid=uuid.uuid4(),
        record=Record.unscoped.get(uid=body["record_uid"]),
        template_version=phq9.versions.get(version=1),
        env=b"cifrado",
        author=therapist,
        appointment_uid=appt.uid,
    )
    assert me.get("/api/mi-dia").json()["citas"][0]["resultado"] == str(result.uid)


@pytest.mark.usefixtures("sqlite_plans")
def test_my_day_todays_notes_do_not_walk_all_my_notes(
    agenda: Agenda, login_as: Callable[[User], Client]
) -> None:
    """Prueba de carga (14d): «mis notas de hoy» recorría mis 125,000 notas por un índice de autor."""
    therapist = agenda.therapists[0]
    _open_today(agenda, therapist)
    me = login_as(therapist)
    plans = _note_plans(lambda: me.get("/api/mi-dia"), where='"created_at" >=')
    assert plans and not any("(author_id=?)" in p for p in plans), plans


def test_my_day_queries_do_not_grow_with_appointments(
    agenda: Agenda, login_as: Callable[[User], Client]
) -> None:
    """Prueba de carga (14d): Mi día preguntaba por los expedientes de cada cita por separado."""
    therapist = agenda.therapists[0]
    _open_today(agenda, therapist)
    me = login_as(therapist)
    book(agenda.org, **book_kwargs(agenda, start=_today_at(agenda, 10)))

    def queries() -> int:
        with CaptureQueriesContext(connection) as captured:
            assert me.get("/api/mi-dia").status_code == 200
        return len(captured)

    queries()  # la primera renueva la sesión
    one = queries()
    for hour in (12, 14):
        book(agenda.org, **book_kwargs(agenda, start=_today_at(agenda, hour)))
    assert queries() == one


def test_next_session(
    agenda: Agenda,
    login_as: Callable[[User], Client],
    make_member: Callable[..., User],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """/api/mi-dia/siguiente: mi cita en curso o la siguiente, con el expediente donde está «Para la
    siguiente sesión». «hoy» se queda en el día de la organización; «proxima» sigue a otros días."""
    therapist = agenda.therapists[0]
    bundle, _recovery = make_bundle()
    services.register_user_keys(therapist, bundle)
    services.grant_org_key(agenda.org, therapist)
    agenda.org.patient_ownership = "therapist"
    agenda.org.save()
    me = login_as(therapist)
    body = client.new_record(keys.random_key(), {therapist.pk: keys.b64d(bundle["publica"])})
    assert post(me, "/api/expedientes", {"pacientes": [agenda.patient.pk], **body}).status_code == 200
    # El «ahora» va entre las citas, no en el reloj real: martes 3 de noviembre a las 11:00.
    monkeypatch.setattr(timezone, "now", lambda: local(1, 11))

    def siguiente(alcance: str) -> object:
        return me.get(f"/api/mi-dia/siguiente?alcance={alcance}").json()["cita"]

    assert siguiente("hoy") is None and siguiente("proxima") is None
    book(agenda.org, **book_kwargs(agenda, start=local(1, 8)))  # ya pasó
    book(agenda.org, **book_kwargs(agenda, therapist=agenda.therapists[1], start=local(1, 12)))  # no es mía
    tomorrow = book(agenda.org, **book_kwargs(agenda, start=local(2, 10)))
    assert siguiente("hoy") is None
    assert siguiente("proxima")["uid"] == str(tomorrow.uid)  # type: ignore[index]
    book(agenda.org, **book_kwargs(agenda, start=local(1, 10, 30), status="cancelada"))
    assert siguiente("hoy") is None
    later = book(agenda.org, **book_kwargs(agenda, start=local(1, 14)))
    assert siguiente("hoy")["uid"] == str(later.uid)  # type: ignore[index]
    now = book(agenda.org, **book_kwargs(agenda, start=local(1, 10, 40)))  # en curso: 10:40 a 11:30
    cita = siguiente("proxima")
    assert cita["uid"] == str(now.uid) and cita["expedientes"] == [body["record_uid"]]  # type: ignore[index]
    assert AuditEvent.objects.filter(action="agenda.siguiente").count() == 7
    assert me.get("/api/mi-dia/siguiente?alcance=otro").status_code == 422
    for role in (Role.RECEPCIONISTA, Role.AUDITOR):
        assert login_as(make_member(agenda.org, role)).get("/api/mi-dia/siguiente").status_code == 403
