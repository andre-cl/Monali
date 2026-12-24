"""/api/panel/clinico (fase 11g): los sobres de diagnósticos y pruebas de MIS expedientes en
una sola llamada, para que el navegador calcule las estadísticas clínicas. El servidor no agrega nada."""

import uuid
from typing import Any

import pytest

from apps.audit.models import AuditEvent
from apps.orgs.models import Organization, Role
from apps.orgs.permissions import can
from apps.records import client
from apps.records.models import Record
from tests.assessments.test_results import RISK, _apply
from tests.records.conftest import Clinician, clinician, org, patient
from tests.records.test_api import _create, _write

pytestmark = pytest.mark.django_db
__all__ = ["clinician", "org", "patient"]  # fixtures del "navegador" de tests/records

URL = "/api/panel/clinico"
CANARY = "CANARIO-11G"
DX = {"diagnosticos": [{"codigo": "F32.1", "descripcion": CANARY}], "texto": CANARY}


@pytest.fixture
def setup(org: Organization, clinician: Any, patient: Any) -> tuple[Clinician, uuid.UUID, bytes]:
    therapist = clinician()
    uid, key = _create(therapist, org, [patient()])
    _write(therapist, uid, key, "diagnosticos", 1, {"diagnosticos": [], "texto": ""})
    _write(therapist, uid, key, "diagnosticos", 2, DX)
    assert _apply(therapist, uid, key, RISK).status_code == 200
    return therapist, uid, key


def test_trae_la_ultima_version_y_los_resultados_de_mis_expedientes(setup: Any) -> None:
    therapist, uid, key = setup
    antes = AuditEvent.objects.order_by("-id").values_list("id", flat=True).first()
    body = therapist.http.get(URL).json()
    [exp] = body["expedientes"]
    assert exp["uid"] == str(uid) and exp["llaves"][0]["sobre"]
    dx = exp["diagnosticos"]
    assert dx["version"] == 2
    assert client.decrypt_section(key, uid, "diagnosticos", 2, dx["sobre"]) == DX
    assert [(r["clave"], r["con_alerta"]) for r in exp["resultados"]] == [("phq9", True)]
    # Un solo evento en la bitácora, no uno por expediente.
    assert list(AuditEvent.objects.filter(id__gt=antes).values_list("action", "data")) == [
        ("panel.clinico", {"expedientes": 1, "resultados": 1, "despues": 0})
    ]


def test_sin_entrega_no_hay_expediente(setup: Any, clinician: Any) -> None:
    """Un admin solo ve las estadísticas de los expedientes de los que tiene llave."""
    assert clinician(Role.ADMIN).http.get(URL).json() == {"expedientes": [], "siguiente": None}


def test_excluye_los_bloqueados_por_arco(setup: Any) -> None:
    therapist, uid, _key = setup
    Record.unscoped.filter(uid=uid).update(blocked_at="2026-01-01T00:00Z")
    assert therapist.http.get(URL).json() == {"expedientes": [], "siguiente": None}


def test_expediente_sin_diagnosticos(org: Organization, clinician: Any, patient: Any) -> None:
    therapist = clinician()
    _create(therapist, org, [patient()])
    [exp] = therapist.http.get(URL).json()["expedientes"]
    assert exp["diagnosticos"] is None and exp["resultados"] == []


@pytest.mark.parametrize("role", list(Role))
def test_permiso(role: Role, clinician: Any) -> None:
    status = clinician(role).http.get(URL).status_code
    assert status == (200 if can(role, "expedientes.ver") else 403)


def test_ninguna_respuesta_trae_la_capa_b(setup: Any) -> None:
    therapist, _uid, _key = setup
    assert CANARY not in therapist.http.get(URL).content.decode()


def test_paginado(org: Organization, clinician: Any, patient: Any, monkeypatch: Any) -> None:
    from apps.dashboard import api

    monkeypatch.setattr(api, "PAGE", 2)
    therapist = clinician()
    uids = {str(_create(therapist, org, [patient()])[0]) for _i in range(3)}
    first = therapist.http.get(URL).json()
    assert len(first["expedientes"]) == 2 and first["siguiente"]
    second = therapist.http.get(URL, {"despues": first["siguiente"]}).json()
    assert second["siguiente"] is None
    assert {e["uid"] for e in first["expedientes"] + second["expedientes"]} == uids
