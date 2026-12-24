"""Fase 10b: con folio y código el paciente ve, confirma, cancela o reprograma su cita."""

from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

import pytest
from django.test import Client
from django.utils import timezone

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.scheduling.models import Appointment, BookingRequest
from apps.scheduling.services import approve
from tests.conftest import post
from tests.scheduling.conftest import CONTACT, Agenda, future_monday

pytestmark = pytest.mark.django_db

BASE = "/api/public/v1/consultorio-prueba"


def _ask(a: Agenda, days: int = 0) -> dict[str, Any]:
    body = {
        "terapeuta": a.therapists[0].pk,
        "tipo": a.type.pk,
        "inicio": (future_monday() + timedelta(days=days)).isoformat(),
        **CONTACT,
    }
    response = post(Client(), f"{BASE}/solicitudes", body)
    assert response.status_code == 201
    answer: dict[str, Any] = response.json()
    return answer


def _do(folio: str, code: str, action: str = "", **extra: Any) -> Any:
    path = f"{BASE}/citas/{folio}" + (f"/{action}" if action else "")
    return post(Client(), path, {"codigo": code, **extra})


def _approved(a: Agenda) -> tuple[dict[str, Any], Appointment]:
    asked = _ask(a)
    req = BookingRequest.unscoped.get(folio=asked["folio"])
    return asked, approve(req, patient=a.patient, room=a.rooms[0], by=a.admin)


def test_a_request_returns_a_folio_and_a_code_stored_only_as_hash(open_agenda: Agenda) -> None:
    asked = _ask(open_agenda)
    assert len(asked["folio"]) == 8 and asked["codigo"].isdigit() and len(asked["codigo"]) == 6
    req = BookingRequest.unscoped.get()
    assert req.folio == asked["folio"] and asked["codigo"] not in req.code_hash


def test_the_patient_sees_the_request_without_contact(open_agenda: Agenda) -> None:
    asked = _ask(open_agenda)
    seen = _do(asked["folio"].lower(), asked["codigo"])  # el folio se acepta en minúsculas
    assert seen.status_code == 200
    body = seen.json()
    assert (body["estado"], body["tipo"], body["confirmada"]) == ("pendiente", "Sesión", False)
    for secret in CONTACT.values():
        assert secret not in seen.content.decode()
    assert AuditEvent.objects.filter(action="agenda.paciente_ver").exists()


def test_five_wrong_codes_lock_the_folio(open_agenda: Agenda) -> None:
    asked = _ask(open_agenda)
    wrong = "000000" if asked["codigo"] != "000000" else "111111"
    for _i in range(5):
        response = _do(asked["folio"], wrong)
        assert (response.status_code, response.json()["code"]) == (404, "folio")
    locked = _do(asked["folio"], asked["codigo"])  # ya ni con el bueno
    assert (locked.status_code, locked.json()["code"]) == (404, "folio")
    assert AuditEvent.objects.filter(action="agenda.folio_fallido").count() == 6  # el bloqueado también


def test_a_thousand_guesses_are_throttled(open_agenda: Agenda) -> None:
    codes = [_do(f"{i:08d}", "123456").status_code for i in range(1000)]
    assert 200 not in codes and codes.count(429) >= 960  # 30 por hora y por IP


def test_cancel_a_pending_request_frees_the_slot_and_forgets_the_contact(open_agenda: Agenda) -> None:
    asked = _ask(open_agenda)
    assert _do(asked["folio"], asked["codigo"], "cancelar").status_code == 200
    req = BookingRequest.unscoped.get()
    assert (req.status, req.contact_env) == ("cancelada", None)
    assert _ask(open_agenda)["folio"] != asked["folio"]  # el hueco quedó libre
    again = _do(asked["folio"], asked["codigo"], "cancelar")
    assert (again.status_code, again.json()["code"]) == (409, "solicitud")


def test_reschedule_a_pending_request_only_to_a_free_slot(open_agenda: Agenda) -> None:
    asked, other = _ask(open_agenda), _ask(open_agenda, days=2)
    taken = _do(asked["folio"], asked["codigo"], "reprogramar", inicio=other["inicio"])
    assert (taken.status_code, taken.json()["code"]) == (409, "hueco")
    later = (future_monday() + timedelta(days=1)).isoformat()
    moved = _do(asked["folio"], asked["codigo"], "reprogramar", inicio=later)
    assert moved.status_code == 200
    assert BookingRequest.unscoped.get(folio=asked["folio"]).start == future_monday() + timedelta(days=1)
    assert AuditEvent.objects.filter(action="agenda.paciente_reprogramar").exists()


def test_confirm_attendance_only_on_an_approved_appointment(open_agenda: Agenda) -> None:
    pending = _ask(open_agenda, days=3)
    early = _do(pending["folio"], pending["codigo"], "confirmar")
    assert (early.status_code, early.json()["code"]) == (409, "solicitud")
    asked, appt = _approved(open_agenda)
    assert _do(asked["folio"], asked["codigo"], "confirmar").status_code == 200
    appt.refresh_from_db()
    assert appt.patient_confirmed_at is not None
    assert _do(asked["folio"], asked["codigo"]).json()["confirmada"] is True


def test_cancel_an_approved_appointment_respects_the_policy(open_agenda: Agenda) -> None:
    asked, appt = _approved(open_agenda)
    open_agenda.org.cancel_min_hours = 24 * 30  # la cita es en 7 a 13 días
    open_agenda.org.save()
    late = _do(asked["folio"], asked["codigo"], "cancelar")
    assert (late.status_code, late.json()["code"]) == (409, "politica")
    assert _do(asked["folio"], asked["codigo"]).json()["se_puede_cambiar"] is False
    open_agenda.org.cancel_min_hours = 24
    open_agenda.org.save()
    assert _do(asked["folio"], asked["codigo"], "cancelar").status_code == 200
    appt.refresh_from_db()
    assert appt.status == Appointment.Status.CANCELADA
    assert _do(asked["folio"], asked["codigo"]).json()["estado"] == "cancelada"


def test_reschedule_an_approved_appointment_even_over_itself(open_agenda: Agenda) -> None:
    asked, appt = _approved(open_agenda)
    half_hour = (appt.start + timedelta(minutes=30)).isoformat()  # se encima con ella misma
    assert _do(asked["folio"], asked["codigo"], "reprogramar", inicio=half_hour).status_code == 200
    appt.refresh_from_db()
    assert appt.start == future_monday() + timedelta(minutes=30)


def test_the_policy_is_public_and_editable_by_the_admin(
    open_agenda: Agenda, login_as: Callable[[User], Client]
) -> None:
    assert Client().get(BASE).json()["cancelacion_horas"] == 24
    admin = login_as(open_agenda.admin)
    changed = post(admin, "/api/org", {"cancelacion_horas": 48}, method="patch").json()
    assert changed["cancelacion_horas"] == 48
    assert Client().get(BASE).json()["cancelacion_horas"] == 48


def test_the_booking_window_is_public_editable_and_enforced(
    open_agenda: Agenda, login_as: Callable[[User], Client]
) -> None:
    admin = login_as(open_agenda.admin)
    for wrong in (0, 25):
        assert post(admin, "/api/org", {"reservas_meses": wrong}, method="patch").status_code == 422
    assert post(admin, "/api/org", {"reservas_meses": 1}, method="patch").json()["reservas_meses"] == 1
    limit = date.fromisoformat(Client().get(BASE).json()["reservas_hasta"])
    assert 28 <= (limit - timezone.localdate()).days <= 31
    body = {"terapeuta": open_agenda.therapists[0].pk, "tipo": open_agenda.type.pk, **CONTACT}
    late = future_monday() + timedelta(weeks=6)
    response = post(Client(), f"{BASE}/solicitudes", {**body, "inicio": late.isoformat()})
    assert (response.status_code, response.json()["code"]) == (409, "hueco")


def test_the_agenda_sees_the_folio(open_agenda: Agenda, login_as: Callable[[User], Client]) -> None:
    asked = _ask(open_agenda)
    listed = login_as(open_agenda.admin).get("/api/agenda/solicitudes").json()
    assert listed[0]["folio"] == asked["folio"]
