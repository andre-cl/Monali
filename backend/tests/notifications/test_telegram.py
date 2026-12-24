"""El paciente se suscribe al bot con un deep link; Monali lo lee con getUpdates."""

import datetime as dt
from typing import Any

import pytest
from django.core.management import call_command
from django.test import Client
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.notifications import services
from apps.notifications.models import TelegramInvite
from apps.orgs.models import Organization
from apps.orgs.scope import activate
from apps.orgs.services import hash_token
from apps.patients.models import Patient
from apps.patients.services import get_data
from tests.conftest import database_contains, fake, post
from tests.notifications.conftest import TOKEN, FakeAPI

pytestmark = pytest.mark.django_db
ME = {"ok": True, "result": {"username": "consultorio_bot"}}


@pytest.fixture
def patient_id(admin: Client, api: FakeAPI) -> int:
    post(admin, "/api/avisos/telegram", {"activo": True, "valores": {"token": TOKEN}}, method="put")
    api.replies = {"/getMe": ME, "/sendMessage": {"ok": True, "result": {"message_id": 1}}}
    body = {"nombres": fake.first_name(), "apellidos": fake.last_name()}
    patient: int = post(admin, "/api/pacientes", body).json()["id"]
    return patient


def _invite(admin: Client, patient_id: int) -> str:
    res = post(admin, f"/api/avisos/pacientes/{patient_id}/telegram")
    assert res.status_code == 200
    link: str = res.json()["link"]
    prefix = "https://t.me/consultorio_bot?start="
    assert link.startswith(prefix)
    return link.removeprefix(prefix)


def _updates(api: FakeAPI, *items: tuple[int, str, int]) -> None:
    api.replies["/getUpdates"] = {
        "ok": True,
        "result": [
            {"update_id": u, "message": {"text": text, "chat": {"id": chat}}} for u, text, chat in items
        ],
    }


def _patient(org: Organization, patient_id: int) -> dict[str, Any]:
    with activate(org.pk):
        return get_data(Patient.objects.get(pk=patient_id))


def test_patient_subscribes_with_the_deep_link(
    admin: Client, api: FakeAPI, org: Organization, patient_id: int
) -> None:
    token = _invite(admin, patient_id)
    assert len(token) >= 22  # 128 bits
    assert TelegramInvite.unscoped.get().token_hash == hash_token(token)
    assert database_contains(token) == []

    _updates(api, (10, f"/start {token}", 555), (11, "/start inventado", 556), (12, "hola", 557))
    call_command("monali_telegram")

    assert _patient(org, patient_id)["telegram"] == "555"
    assert TelegramInvite.unscoped.get().used_at is not None
    assert services.config(org, "telegram")["offset"] == 13  # no vuelve a leer los mismos
    assert api.bodies("/getUpdates")[-1]["offset"] == 0
    assert [b["chat_id"] for b in api.bodies("/sendMessage")] == ["555", "556"]  # al inventado se le avisa
    assert AuditEvent.objects.filter(action="pacientes.telegram_invitar").count() == 1
    assert AuditEvent.objects.filter(action="pacientes.telegram_suscrito").count() == 1

    # El mismo link no sirve dos veces, ni para otra persona.
    _updates(api, (13, f"/start {token}", 999))
    call_command("monali_telegram")
    assert api.bodies("/getUpdates")[-1]["offset"] == 13
    assert _patient(org, patient_id)["telegram"] == "555"


def test_expired_invite_is_ignored(admin: Client, api: FakeAPI, org: Organization, patient_id: int) -> None:
    token = _invite(admin, patient_id)
    TelegramInvite.unscoped.update(expires_at=timezone.now() - dt.timedelta(seconds=1))
    _updates(api, (1, f"/start {token}", 555))
    call_command("monali_telegram")
    assert "telegram" not in _patient(org, patient_id)


def test_without_telegram_nothing_is_polled(
    admin: Client, api: FakeAPI, org: Organization, patient_id: int
) -> None:
    post(admin, "/api/avisos/telegram", {"activo": False}, method="put")
    call_command("monali_telegram")
    assert api.bodies("/getUpdates") == []
    assert post(admin, f"/api/avisos/pacientes/{patient_id}/telegram").status_code == 422
