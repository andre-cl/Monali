"""El proveedor de IA, simulado: las pruebas no salen a internet (pytest-socket)."""

import uuid
from collections.abc import Callable

import pytest
from django.test import Client

from apps.accounts.models import User
from apps.ai import services
from apps.orgs.models import Organization, Role
from apps.records.models import Consent
from tests.notifications.conftest import FakeAPI
from tests.records.conftest import (
    Clinician,
    clinician,  # noqa: F401  (fixture de expedientes, fase 13c)
)

WHISPER = {"stt_url": "http://whisper:8080/v1", "stt_model": "whisper-1"}


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> FakeAPI:
    fake = FakeAPI()
    fake.max_timeout = 300  # un modelo local en CPU tarda (y la transcripción, más)
    monkeypatch.setattr("apps.ai.providers.urlopen", fake)
    return fake


@pytest.fixture
def org(make_org: Callable[..., Organization]) -> Organization:
    return make_org()


@pytest.fixture
def admin(org: Organization, make_member: Callable[..., User], login_as: Callable[[User], Client]) -> Client:
    return login_as(make_member(org))


@pytest.fixture
def grabacion(
    org: Organization,
    clinician: Callable[..., Clinician],  # noqa: F811  (el fixture importado arriba)
    api: FakeAPI,
) -> tuple[Clinician, uuid.UUID]:
    """IA y transcripción configuradas, expediente con consentimiento de grabación vigente."""
    from tests.ai.test_funciones import OLLAMA, _consent, _patient  # evita importar pruebas al cargar
    from tests.records.test_api import _create

    services.save(org, True, *OLLAMA, "", **WHISPER)
    therapist = clinician(Role.TERAPEUTA)
    uid, _key = _create(therapist, org, [_patient(org)])
    _consent(uid, therapist.user, Consent.Kind.GRABACION)
    api.replies["/audio/transcriptions"] = {"text": "Paciente: hoy dormí mejor."}
    return therapist, uid
