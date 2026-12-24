"""La campana de Mi día: lo que el paciente cancela o reprograma con su folio queda como aviso
hasta que alguien de la agenda lo ve."""

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

import pytest
from django.test import Client

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.orgs.models import Role
from apps.scheduling.models import Appointment, BookingNotice, BookingRequest
from apps.scheduling.services import approve, change
from tests.conftest import post
from tests.scheduling.conftest import CONTACT, Agenda, future_monday

pytestmark = pytest.mark.django_db

BASE = "/api/public/v1/consultorio-prueba"


def _ask(a: Agenda, therapist: User | None = None) -> dict[str, Any]:
    body = {
        "terapeuta": (therapist or a.therapists[0]).pk,
        "tipo": a.type.pk,
        "inicio": future_monday().isoformat(),
        **CONTACT,
    }
    response = post(Client(), f"{BASE}/solicitudes", body)
    assert response.status_code == 201
    answer: dict[str, Any] = response.json()
    return answer


def _do(asked: dict[str, Any], action: str, **extra: Any) -> Any:
    return post(Client(), f"{BASE}/citas/{asked['folio']}/{action}", {"codigo": asked["codigo"], **extra})


def _approved(a: Agenda) -> tuple[dict[str, Any], Appointment]:
    asked = _ask(a)
    req = BookingRequest.unscoped.get(folio=asked["folio"])
    return asked, approve(req, patient=a.patient, room=a.rooms[0], by=a.admin)


def _notices(client: Client) -> list[dict[str, Any]]:
    response = client.get("/api/agenda/avisos")
    assert response.status_code == 200
    listed: list[dict[str, Any]] = response.json()
    return listed


def test_the_patient_cancels_an_approved_appointment(
    open_agenda: Agenda, login_as: Callable[[User], Client]
) -> None:
    asked, appt = _approved(open_agenda)
    assert _do(asked, "cancelar").status_code == 200
    [notice] = _notices(login_as(open_agenda.admin))
    assert notice["tipo"] == "cancelo" and notice["nombre"] == "Ana Prueba López"
    assert datetime.fromisoformat(notice["antes"]) == appt.start
    assert (notice["despues"], notice["cita"]) == (None, str(appt.uid))


def test_a_cancelled_request_keeps_the_name_in_the_notice_only(
    open_agenda: Agenda, login_as: Callable[[User], Client]
) -> None:
    asked = _ask(open_agenda)
    assert _do(asked, "cancelar").status_code == 200
    assert BookingRequest.unscoped.get().contact_env is None  # la solicitud sigue olvidando el contacto
    [notice] = _notices(login_as(open_agenda.admin))
    assert (notice["tipo"], notice["nombre"], notice["cita"]) == ("cancelo", "Lucía Canario Ruiz", None)
    # Regla 4: el nombre va cifrado en la base.
    assert b"Canario" not in bytes(BookingNotice.unscoped.get().name_env)


def test_the_patient_reschedules(open_agenda: Agenda, login_as: Callable[[User], Client]) -> None:
    asked, appt = _approved(open_agenda)
    later = future_monday() + timedelta(days=1)
    assert _do(asked, "reprogramar", inicio=later.isoformat()).status_code == 200
    [notice] = _notices(login_as(open_agenda.admin))
    assert notice["tipo"] == "reprogramo"
    assert (datetime.fromisoformat(notice["antes"]), datetime.fromisoformat(notice["despues"])) == (
        appt.start,
        later,
    )


def test_a_pending_request_rescheduled_also_notifies(
    open_agenda: Agenda, login_as: Callable[[User], Client]
) -> None:
    asked = _ask(open_agenda)
    later = future_monday() + timedelta(days=1)
    assert _do(asked, "reprogramar", inicio=later.isoformat()).status_code == 200
    [notice] = _notices(login_as(open_agenda.admin))
    assert (notice["tipo"], notice["nombre"]) == ("reprogramo", "Lucía Canario Ruiz")


def test_a_change_made_by_the_agenda_does_not_notify(open_agenda: Agenda) -> None:
    _, appt = _approved(open_agenda)
    change(appt, start=appt.start + timedelta(days=1))
    change(appt, status=Appointment.Status.CANCELADA)
    assert not BookingNotice.unscoped.exists()


def test_therapists_see_only_theirs_and_seen_is_shared(
    open_agenda: Agenda, login_as: Callable[[User], Client], make_member: Callable[..., User]
) -> None:
    _do(_ask(open_agenda), "cancelar")
    _do(_ask(open_agenda, open_agenda.therapists[1]), "cancelar")
    reception = login_as(make_member(open_agenda.org, Role.RECEPCIONISTA))
    assert len(_notices(reception)) == 2
    mine = _notices(login_as(open_agenda.therapists[0]))
    assert len(mine) == 1
    assert "Canario" not in str(AuditEvent.objects.filter(action="agenda.avisos_listar").last().data)  # type: ignore[union-attr]

    seen = post(reception, f"/api/agenda/avisos/{mine[0]['uid']}/visto")
    assert seen.status_code == 200
    assert _notices(login_as(open_agenda.therapists[0])) == []  # lo vio la recepción: ya no sale
    assert len(_notices(reception)) == 1
    assert AuditEvent.objects.filter(action="agenda.aviso_visto").count() == 1
    assert BookingNotice.unscoped.count() == 1  # visto = borrado: el nombre no se queda


def test_a_therapist_cannot_mark_another_ones_notice(
    open_agenda: Agenda, login_as: Callable[[User], Client]
) -> None:
    _do(_ask(open_agenda, open_agenda.therapists[1]), "cancelar")
    notice = BookingNotice.unscoped.get()
    other = post(login_as(open_agenda.therapists[0]), f"/api/agenda/avisos/{notice.uid}/visto")
    assert other.status_code == 404
    assert BookingNotice.unscoped.filter(pk=notice.pk).exists()


def test_notices_need_login() -> None:
    assert Client().get("/api/agenda/avisos").status_code in {401, 403}
