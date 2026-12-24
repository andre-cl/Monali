"""/api/agenda: permisos, visibilidad por rol, tipos, disponibilidad y citas."""

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

import pytest
from django.test import Client
from django.utils import timezone

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.orgs.models import Membership, Role
from apps.patients.models import Patient
from apps.patients.services import set_data
from apps.scheduling.models import Appointment, AvailabilityRule
from tests.conftest import post
from tests.scheduling.conftest import Agenda, local

pytestmark = pytest.mark.django_db


@pytest.fixture
def as_user(login_as: Callable[[User], Client]) -> Callable[[User], Client]:
    return login_as


def _book(client: Client, a: Agenda, **kw: Any) -> Any:
    body = {
        "terapeuta": a.therapists[0].pk,
        "paciente": a.patient.pk,
        "tipo": a.type.pk,
        "sala": a.rooms[0].pk,
        "inicio": local(0, 10).isoformat(),
        **kw,
    }
    return post(client, "/api/agenda/citas", body)


def _member(a: Agenda, make_member: Callable[..., User], role: str) -> User:
    return make_member(a.org, role)


def test_receptionist_books_for_anyone_and_sees_names(
    agenda: Agenda, as_user: Callable[[User], Client], make_member: Callable[..., User]
) -> None:
    reception = as_user(_member(agenda, make_member, Role.RECEPCIONISTA))
    created = _book(reception, agenda).json()
    assert (created["estado"], created["paciente_nombre"]) == ("solicitada", "Ana Prueba López")
    assert created["fin"].startswith("2026-11-02T16:50")  # 10:50 en CDMX = 16:50 UTC
    conflict = _book(reception, agenda, terapeuta=agenda.therapists[1].pk)
    assert (conflict.status_code, conflict.json()["code"]) == (409, "consultorio")
    listed = reception.get("/api/agenda/citas?desde=2026-11-01&hasta=2026-11-08").json()
    assert [c["uid"] for c in listed] == [created["uid"]]
    event = AuditEvent.objects.get(action="agenda.alta")
    assert "Ana" not in str(event.data)


def test_naive_times_are_read_in_the_org_zone(agenda: Agenda, as_user: Callable[[User], Client]) -> None:
    admin = as_user(agenda.admin)
    created = _book(admin, agenda, inicio="2026-11-02T10:00").json()
    assert created["inicio"].startswith("2026-11-02T16:00")


def test_therapist_sees_and_edits_only_own(agenda: Agenda, as_user: Callable[[User], Client]) -> None:
    mine, theirs = as_user(agenda.therapists[0]), as_user(agenda.therapists[1])
    own = _book(mine, agenda).json()
    assert _book(mine, agenda, terapeuta=agenda.therapists[1].pk).json()["code"] == "propia"
    other = _book(as_user(agenda.admin), agenda, terapeuta=agenda.therapists[1].pk, sala=agenda.rooms[1].pk)
    assert other.status_code == 200
    listed = mine.get("/api/agenda/citas?desde=2026-11-01&hasta=2026-11-08").json()
    assert [c["uid"] for c in listed] == [own["uid"]]
    # ?terapeuta=otro no le muestra nada ajeno
    assert (
        mine.get(
            f"/api/agenda/citas?desde=2026-11-01&hasta=2026-11-08&terapeuta={agenda.therapists[1].pk}"
        ).json()
        == []
    )
    assert (
        post(theirs, f"/api/agenda/citas/{own['uid']}", {"estado": "cancelada"}, "patch").status_code == 404
    )
    # Ocupación de salas: ve las dos, sin paciente ni terapeuta.
    busy = mine.get("/api/agenda/ocupacion?desde=2026-11-01&hasta=2026-11-08").json()
    assert len(busy) == 2 and set(busy[0]) == {"sala", "inicio", "fin"}


def test_reschedule_cancel_and_status(agenda: Agenda, as_user: Callable[[User], Client]) -> None:
    admin = as_user(agenda.admin)
    uid = _book(admin, agenda).json()["uid"]
    url = f"/api/agenda/citas/{uid}"
    moved = post(admin, url, {"inicio": local(0, 12).isoformat()}, "patch").json()
    assert moved["inicio"].startswith("2026-11-02T18:00")
    assert post(admin, url, {"inicio": local(0, 6).isoformat()}, "patch").json()["code"] == "fuera_de_horario"
    assert post(admin, url, {"sala": agenda.rooms[2].pk}, "patch").json()["sala"] == agenda.rooms[2].pk
    assert post(admin, url, {"estado": "confirmada"}, "patch").json()["estado"] == "confirmada"
    assert post(admin, url, {"estado": "cancelada"}, "patch").json()["estado"] == "cancelada"
    assert Appointment.unscoped.get(uid=uid).status == "cancelada"
    assert AuditEvent.objects.filter(action="agenda.editar").count() == 4


def test_bad_input(agenda: Agenda, as_user: Callable[[User], Client]) -> None:
    admin = as_user(agenda.admin)
    assert _book(admin, agenda, paciente=999999).status_code == 404
    assert _book(admin, agenda, tipo=999999).status_code == 404
    assert _book(admin, agenda, sala=999999).status_code == 404
    assert _book(admin, agenda, terapeuta=999999).json()["code"] == "terapeuta_invalido"
    too_long = admin.get("/api/agenda/citas?desde=2026-01-01&hasta=2026-12-31")
    assert too_long.json()["code"] == "rango"


def test_blocked_patient_appointments_disappear(agenda: Agenda, as_user: Callable[[User], Client]) -> None:
    admin = as_user(agenda.admin)
    _book(admin, agenda)
    Patient.unscoped.filter(pk=agenda.patient.pk).update(blocked_at="2026-01-01T00:00:00Z")
    assert admin.get("/api/agenda/citas?desde=2026-11-01&hasta=2026-11-08").json() == []
    assert _book(admin, agenda, inicio=local(1, 10).isoformat()).status_code == 404
    assert AuditEvent.objects.filter(action="pacientes.acceso_bloqueado").exists()


def test_appointment_types(agenda: Agenda, as_user: Callable[[User], Client]) -> None:
    admin, therapist = as_user(agenda.admin), as_user(agenda.therapists[0])
    body = {
        "nombre": "Pareja",
        "duracion": 80,
        "precio": "1200.00",
        "color": "#AA3366",
        "modalidad": "presencial",
    }
    created = post(admin, "/api/agenda/tipos", body).json()
    assert (created["duracion"], created["precio"], created["moneda"]) == (80, "1200.00", "MXN")
    assert post(therapist, "/api/agenda/tipos", body).status_code == 403
    for bad in (
        {"color": "rojo"},
        {"duracion": 0},
        {"precio": "-1"},
    ):
        assert post(admin, "/api/agenda/tipos", {**body, **bad}).json()["code"] == "tipo", bad
    both = post(admin, "/api/agenda/tipos", {**body, "modalidad": "ambas"}).json()
    assert both["modalidad"] == "ambas" and "liga" not in both  # la liga es del paciente
    edited = post(admin, f"/api/agenda/tipos/{created['id']}", {"activo": False}, "patch").json()
    assert edited["activo"] is False
    # El formulario de edición cambia también la modalidad y la reserva en línea.
    change = {"modalidad": "en_linea", "reservable": True}
    edited = post(admin, f"/api/agenda/tipos/{created['id']}", change, "patch").json()
    assert (edited["modalidad"], edited["reservable"]) == ("en_linea", True)
    assert {t["nombre"] for t in therapist.get("/api/agenda/tipos").json()} >= {"Sesión", "Pareja"}


def test_availability(
    agenda: Agenda, as_user: Callable[[User], Client], make_member: Callable[..., User]
) -> None:
    therapist = agenda.therapists[0]
    mine, other = as_user(therapist), as_user(agenda.therapists[1])
    url = f"/api/agenda/disponibilidad/{therapist.pk}"
    rules = {"reglas": [{"dia": 0, "desde": "09:00", "hasta": "14:00"}], "descanso": 10}
    assert post(other, url, rules, "put").json()["code"] == "propia"
    saved = post(mine, url, rules, "put").json()
    assert (
        saved["reglas"] == [{"dia": 0, "desde": "09:00:00", "hasta": "14:00:00"}] and saved["descanso"] == 10
    )
    assert AvailabilityRule.unscoped.filter(therapist=therapist).count() == 1
    assert Membership.unscoped.get(user=therapist).buffer_minutes == 10
    assert saved["festivos"] is True  # por omisión trabaja los festivos
    assert post(mine, url, {**rules, "festivos": False}, "put").json()["festivos"] is False
    assert Membership.unscoped.get(user=therapist).works_holidays is False
    assert (
        post(mine, url, {"reglas": [{"dia": 7, "desde": "09:00", "hasta": "10:00"}]}, "put").status_code
        == 400
    )
    assert (
        post(mine, url, {"reglas": [{"dia": 1, "desde": "10:00", "hasta": "09:00"}]}, "put").status_code
        == 400
    )
    exc = post(
        mine,
        f"{url}/excepciones",
        {"desde": local(0, 9).isoformat(), "hasta": local(0, 12).isoformat(), "tipo": "bloqueo"},
    )
    assert exc.status_code == 200
    assert _book(as_user(agenda.admin), agenda).json()["code"] == "fuera_de_horario"
    assert post(mine, f"{url}/excepciones/{exc.json()['id']}", None, "delete").status_code == 200
    assert mine.get(url).json()["excepciones"] == []
    receptionist = as_user(make_member(agenda.org, Role.RECEPCIONISTA))
    assert receptionist.get(url).status_code == 200  # la ve para agendar
    assert post(receptionist, url, rules, "put").status_code == 403


def test_online_appointment_carries_the_patient_link(
    agenda: Agenda, as_user: Callable[[User], Client]
) -> None:
    liga = "https://meet.ejemplo.mx/ana"
    set_data(agenda.patient, {"nombres": "Ana", "apellidos": "Prueba López", "liga": liga})
    agenda.patient.save()
    admin = as_user(agenda.admin)
    online = _book(admin, agenda, tipo=agenda.online.pk, sala=None).json()
    assert online["liga"] == liga
    in_person = _book(admin, agenda, inicio=local(1, 10).isoformat()).json()
    assert in_person["liga"] == ""  # presencial: no se ofrece la liga


def test_past_exceptions_are_hidden(agenda: Agenda, as_user: Callable[[User], Client]) -> None:
    """Las excepciones que ya terminaron no afectan nada: no se listan para no llenar la pantalla."""
    therapist = agenda.therapists[0]
    mine = as_user(therapist)
    url = f"/api/agenda/disponibilidad/{therapist.pk}"
    now = timezone.now()
    for start in (now - timedelta(days=2), now + timedelta(days=1)):
        end = start + timedelta(hours=3)
        body = {"desde": start.isoformat(), "hasta": end.isoformat(), "tipo": "extra"}
        assert post(mine, f"{url}/excepciones", body).status_code == 200
    shown = mine.get(url).json()["excepciones"]
    assert len(shown) == 1 and datetime.fromisoformat(shown[0]["desde"]) > now


def test_org_time_zone_is_validated(agenda: Agenda, as_user: Callable[[User], Client]) -> None:
    admin = as_user(agenda.admin)
    assert post(admin, "/api/org", {"zona_horaria": "Marte/Olympus"}, "patch").status_code == 400
    assert (
        post(admin, "/api/org", {"zona_horaria": "America/Tijuana"}, "patch").json()["zona_horaria"]
        == "America/Tijuana"
    )


def test_room_with_appointments_cannot_be_deleted(agenda: Agenda, as_user: Callable[[User], Client]) -> None:
    admin = as_user(agenda.admin)
    _book(admin, agenda)
    response = post(admin, f"/api/org/salas/{agenda.rooms[0].pk}", None, "delete")
    assert (response.status_code, response.json()["code"]) == (409, "conflicto")


def test_supervisor_and_auditor_get_403(
    agenda: Agenda, as_user: Callable[[User], Client], make_member: Callable[..., User]
) -> None:
    for role in (Role.SUPERVISOR, Role.AUDITOR):
        client = as_user(make_member(agenda.org, role))
        assert client.get("/api/agenda/citas?desde=2026-11-01&hasta=2026-11-08").status_code == 403
        assert client.get("/api/agenda/tipos").status_code == 403


def test_therapists_for_booking(
    agenda: Agenda, as_user: Callable[[User], Client], make_member: Callable[..., User]
) -> None:
    """La recepción necesita a quién agendarle; el terapeuta solo se ve a sí mismo."""
    reception = as_user(_member(agenda, make_member, Role.RECEPCIONISTA))
    listed = reception.get("/api/agenda/terapeutas").json()
    assert {t["id"] for t in listed} == {*(t.pk for t in agenda.therapists), agenda.admin.pk}
    assert set(listed[0]) == {"id", "nombre"}
    own = as_user(agenda.therapists[0]).get("/api/agenda/terapeutas").json()
    assert [t["id"] for t in own] == [agenda.therapists[0].pk]
    assert as_user(make_member(agenda.org, Role.AUDITOR)).get("/api/agenda/terapeutas").status_code == 403


def test_completed_appointment_is_attention_and_stays_put(
    agenda: Agenda, as_user: Callable[[User], Client]
) -> None:
    """Completada = atención (NOM-004): cuenta para la conservación y ya no se mueve ni se cancela."""
    admin = as_user(agenda.admin)
    uid = _book(admin, agenda, estado="confirmada").json()["uid"]
    url = f"/api/agenda/citas/{uid}"
    assert Patient.unscoped.get(pk=agenda.patient.pk).last_attended_at is None
    assert post(admin, url, {"estado": "completada"}, "patch").json()["estado"] == "completada"
    appt = Appointment.unscoped.get(uid=uid)
    assert Patient.unscoped.get(pk=agenda.patient.pk).last_attended_at == appt.start
    for change in (
        {"estado": "cancelada"},
        {"inicio": local(0, 12).isoformat()},
        {"sala": agenda.rooms[2].pk},
    ):
        response = post(admin, url, change, "patch")
        assert response.status_code == 409 and response.json()["code"] == "completada", change
    assert Appointment.unscoped.get(uid=uid).status == "completada"


def test_last_attention_never_goes_back(agenda: Agenda, as_user: Callable[[User], Client]) -> None:
    """Marcar después una cita más vieja no borra una atención más reciente."""
    admin = as_user(agenda.admin)
    later = _book(admin, agenda, estado="confirmada", inicio=local(1, 10).isoformat()).json()["uid"]
    earlier = _book(admin, agenda, estado="confirmada").json()["uid"]
    post(admin, f"/api/agenda/citas/{later}", {"estado": "completada"}, "patch")
    post(admin, f"/api/agenda/citas/{earlier}", {"estado": "completada"}, "patch")
    assert (
        Patient.unscoped.get(pk=agenda.patient.pk).last_attended_at
        == Appointment.unscoped.get(uid=later).start
    )


def test_cancelling_a_series_keeps_completed_ones(
    agenda: Agenda, as_user: Callable[[User], Client], monkeypatch: pytest.MonkeyPatch
) -> None:
    admin = as_user(agenda.admin)
    body = {
        "terapeuta": agenda.therapists[0].pk,
        "paciente": agenda.patient.pk,
        "tipo": agenda.type.pk,
        "sala": agenda.rooms[0].pk,
        "inicio": local(28, 10).isoformat(),  # lunes 30 de noviembre y lunes 7 de diciembre
        "estado": "confirmada",
        "repetir": "FREQ=WEEKLY;COUNT=2",
    }
    made = post(admin, "/api/agenda/series", body).json()
    first, second = (c["uid"] for c in made["citas"])
    post(admin, f"/api/agenda/citas/{first}", {"estado": "completada"}, "patch")
    # La serie cancela solo lo que no ha empezado: el «ahora» va entre las dos citas, no en el reloj real.
    monkeypatch.setattr(timezone, "now", lambda: local(28, 12))
    assert post(
        admin, f"/api/agenda/series/{made['citas'][0]['serie']}", {"estado": "cancelada"}, "patch"
    ).json() == {"canceladas": 1}
    assert Appointment.unscoped.get(uid=first).status == "completada"
    assert Appointment.unscoped.get(uid=second).status == "cancelada"


def test_appointment_type_that_applies_a_test(
    agenda: Agenda, as_user: Callable[[User], Client], make_org: Callable[..., Any]
) -> None:
    """Fase 8d: un tipo de cita puede aplicar una prueba de la organización o incluida."""
    from apps.templates_engine.models import Template

    admin = as_user(agenda.admin)
    phq9 = Template.objects.get(key="phq9")
    body = {
        "nombre": "Aplicación PHQ-9",
        "duracion": 20,
        "precio": "0",
        "color": "#336699",
        "prueba": phq9.pk,
    }
    created = post(admin, "/api/agenda/tipos", body).json()
    assert created["prueba"] == phq9.pk
    soap = Template.objects.get(key="soap")  # una plantilla de nota no es una prueba
    foreign = Template.objects.create(organization=make_org(), key="ajena", kind=Template.Kind.PRUEBA)
    for bad in (soap.pk, foreign.pk, 999999):
        response = post(admin, "/api/agenda/tipos", {**body, "prueba": bad})
        assert response.json()["code"] == "prueba", bad
    url = f"/api/agenda/tipos/{created['id']}"
    assert post(admin, url, {"nombre": "PHQ-9"}, "patch").json()["prueba"] == phq9.pk  # sin tocarla
    assert post(admin, url, {"prueba": None}, "patch").json()["prueba"] is None
    assert post(admin, url, {"prueba": soap.pk}, "patch").json()["code"] == "prueba"
