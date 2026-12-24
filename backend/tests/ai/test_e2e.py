"""IA en modo E2E (fase 13d): el servidor nunca recibe texto claro.

El navegador desidentifica con las reglas del país (que le da el servidor junto con los nombres de
los pacientes) y luego, o llama directo al proveedor local, o manda por el servidor el texto ya
enmascarado tras aceptar una advertencia.
"""

import uuid
from pathlib import Path
from typing import Any

import pytest
from django.test import Client, override_settings

from apps.ai import services
from apps.ai.prompts import INSTRUCCIONES
from apps.audit.models import AuditEvent
from apps.core_country import get_country_pack
from apps.orgs.models import Organization
from apps.records.models import Consent
from tests.ai.test_funciones import OLLAMA, _ask, _deid, ready  # noqa: F401  (fixture)
from tests.notifications.conftest import FakeAPI
from tests.records.conftest import Clinician

pytestmark = pytest.mark.django_db

NAVEGADOR = ["http://localhost:11434"]


@pytest.fixture
def e2e(ready: tuple[Clinician, uuid.UUID], org: Organization) -> tuple[Clinician, uuid.UUID]:  # noqa: F811
    Organization.objects.filter(pk=org.pk).update(encryption=Organization.Encryption.E2E)
    return ready


def _status(who: Clinician) -> Any:
    return who.http.get("/api/ia/estado").json()


def test_status_offers_direct_route_only_for_allowed_keyless_origin(
    e2e: tuple[Clinician, uuid.UUID], org: Organization
) -> None:
    therapist, _uid = e2e
    assert _status(therapist) == {"disponible": True, "modo": "e2e", "directo": None}
    with override_settings(IA_NAVEGADOR=NAVEGADOR):
        directo = {"base_url": "http://localhost:11434/v1", "modelo": "llama3.1"}
        assert _status(therapist)["directo"] == directo
        services.save(org, True, *OLLAMA, "llave-secreta")  # la llave nunca va al navegador
        assert _status(therapist)["directo"] is None
    Organization.objects.filter(pk=org.pk).update(encryption=Organization.Encryption.STANDARD)
    with override_settings(IA_NAVEGADOR=NAVEGADOR):
        assert _status(therapist) == {"disponible": True, "modo": "standard", "directo": None}


def test_server_never_deidentifies_plain_text_in_e2e(e2e: tuple[Clinician, uuid.UUID], api: FakeAPI) -> None:
    therapist, uid = e2e
    res = _deid(therapist, uid, "Ana Prueba")
    assert res.status_code == 422 and res.json()["code"] == "ia_e2e"
    assert api.calls == []


def test_rules_bring_patterns_patient_names_and_prompts(e2e: tuple[Clinician, uuid.UUID]) -> None:
    therapist, uid = e2e
    res = therapist.http.get(f"/api/ia/expedientes/{uid}/reglas")
    assert res.status_code == 200
    body = res.json()
    assert body["patrones"] == dict(get_country_pack().deid_patterns)
    assert body["nombres"] == ["Ana Prueba"]  # los pone el servidor, desde la capa A
    assert body["instrucciones"] == INSTRUCCIONES
    event = AuditEvent.objects.get(action="ia.desidentificar")
    assert event.data == {"expediente": str(uid), "en": "navegador"}


def test_server_route_needs_the_warning_accepted(e2e: tuple[Clinician, uuid.UUID], api: FakeAPI) -> None:
    therapist, uid = e2e
    res = _ask(therapist, uid, "[PERSONA_1] duerme mal.")
    assert res.status_code == 422 and res.json()["code"] == "advertencia"
    assert api.calls == []
    res = therapist.post(
        f"/api/ia/expedientes/{uid}/consultar",
        {"funcion": "tldr", "texto": "[PERSONA_1] duerme mal.", "advertencia_aceptada": True},
    )
    assert res.status_code == 200
    assert len(api.bodies("/chat/completions")) == 1


def test_direct_use_is_audited_without_content(e2e: tuple[Clinician, uuid.UUID], api: FakeAPI) -> None:
    therapist, uid = e2e
    res = therapist.post(f"/api/ia/expedientes/{uid}/uso", {"funcion": "temas"})
    assert res.status_code == 204
    event = AuditEvent.objects.get(action="ia.consultar")
    assert event.data == {"expediente": str(uid), "funcion": "temas", "local": True, "directo": True}
    assert api.calls == []


def test_rules_and_direct_use_need_consent(e2e: tuple[Clinician, uuid.UUID]) -> None:
    therapist, uid = e2e
    Consent.unscoped.filter(record__uid=uid).update(revoked_at="2026-01-01T00:00:00Z")
    assert therapist.http.get(f"/api/ia/expedientes/{uid}/reglas").status_code == 403
    assert therapist.post(f"/api/ia/expedientes/{uid}/uso", {"funcion": "tldr"}).status_code == 403


@pytest.fixture
def dist(tmp_path: Path) -> Path:
    (tmp_path / "index.html").write_text("<!doctype html><title>Monali</title>")
    return tmp_path


def test_csp_opens_connect_src_only_for_configured_origins(dist: Path) -> None:
    with override_settings(WHITENOISE_ROOT=str(dist)):
        default = Client().get("/pacientes")["Content-Security-Policy"]
        assert "connect-src" not in default
        assert "media-src 'self' blob:" in default  # el reproductor de audio (fase 13g)
        with override_settings(IA_NAVEGADOR=NAVEGADOR):
            policy = Client().get("/pacientes")["Content-Security-Policy"]
    assert "connect-src 'self' http://localhost:11434" in policy
