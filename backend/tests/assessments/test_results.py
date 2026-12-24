"""Fase 8b: resultados de pruebas cifrados por el cliente, de solo inserción, con alertas e interruptores."""

import uuid
from typing import Any

import pytest
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction

from apps.assessments.models import Result
from apps.audit.models import AuditEvent
from apps.crypto import services
from apps.orgs.models import Membership, Organization, Role
from apps.patients.models import Patient
from apps.records import client
from apps.records.models import Record
from apps.templates_engine.models import Template
from tests.conftest import database_contains
from tests.records.conftest import Clinician
from tests.records.test_api import _create

pytestmark = pytest.mark.django_db

CANARY = "CANARIO-8812"
CALM_ANSWERS = {f"r{i}": 0 for i in range(1, 10)}
CALM: dict[str, Any] = {"respuestas": CALM_ANSWERS, "puntajes": {"total": {"puntaje": 0, "corte": 0}}}
RISK: dict[str, Any] = {
    "respuestas": {**CALM_ANSWERS, "r9": 1},
    "puntajes": {"total": {"puntaje": 1, "corte": 0}},
    "alertas": ["r9"],
}


def _key_id(uid: uuid.UUID) -> str:
    latest = services.latest_record_key(uid)
    assert latest is not None
    return latest.key_id


def _apply(
    who: Clinician,
    uid: uuid.UUID,
    key: bytes,
    data: dict[str, Any],
    *,
    test: str = "phq9",
    result_uid: uuid.UUID | None = None,
) -> Any:
    template = Template.objects.get(organization__isnull=True, key=test)
    result_uid = result_uid or uuid.uuid4()
    body = client.encrypt_result(
        key,
        _key_id(uid),
        uid,
        result_uid,
        {"alertas": [], **data},
        template_id=template.pk,
        template_version=1,
    )
    return who.post(f"/api/expedientes/{uid}/pruebas/{result_uid}", body)


@pytest.fixture
def setup(org: Organization, clinician: Any, patient: Any) -> tuple[Clinician, uuid.UUID, bytes]:
    therapist = clinician()
    uid, key = _create(therapist, org, [patient()])
    return therapist, uid, key


def test_apply_and_list_results(setup: Any, clinician: Any) -> None:
    therapist, uid, key = setup
    applied = _apply(therapist, uid, key, RISK)
    assert applied.status_code == 200, applied.content
    assert applied.json()["con_alerta"] is True and applied.json()["origen"] == "sesion"
    listed = therapist.http.get(f"/api/expedientes/{uid}/pruebas").json()
    assert [(r["clave"], r["version_prueba"], r["con_alerta"]) for r in listed] == [("phq9", 1, True)]
    opened = client.decrypt_result(key, uid, uuid.UUID(listed[0]["uid"]), listed[0]["sobre"])
    assert opened == RISK
    assert AuditEvent.objects.filter(action="pruebas.aplicar").count() == 1
    assert AuditEvent.objects.get(action="pruebas.ver").data == {"resultados": 1}
    # Sin entrega del expediente no se ve nada.
    assert clinician().http.get(f"/api/expedientes/{uid}/pruebas").status_code == 404


def test_results_are_insert_only_through_api_orm_and_sql(setup: Any) -> None:
    therapist, uid, key = setup
    result_uid = uuid.uuid4()
    assert _apply(therapist, uid, key, CALM, result_uid=result_uid).status_code == 200
    assert _apply(therapist, uid, key, RISK, result_uid=result_uid).json()["code"] == "resultado"
    stored = Result.unscoped.get()
    assert stored.has_alert is False
    with pytest.raises(ValueError, match="solo inserción"):
        stored.save()
    with pytest.raises(ValueError, match="solo inserción"):
        stored.delete()
    table = Result._meta.db_table
    for sql in (f"UPDATE {table} SET has_alert = has_alert", f"DELETE FROM {table}"):  # noqa: S608
        with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(sql)
    assert Result.unscoped.count() == 1


def test_arco_suppression_deletes_results(org: Organization, clinician: Any, patient: Any) -> None:
    therapist = clinician()
    alone = patient("Sola")
    uid, key = _create(therapist, org, [alone])
    _apply(therapist, uid, key, RISK)
    old = "2015-01-01T00:00:00Z"
    Patient.unscoped.filter(pk=alone.pk).update(blocked_at=old, last_attended_at=old)
    call_command("monali_suprimir_vencidos")
    assert not Record.unscoped.exists() and not Result.unscoped.exists()


def test_server_never_sees_answers(setup: Any) -> None:
    therapist, uid, key = setup
    data = {**CALM, "respuestas": {**CALM_ANSWERS, "nota": CANARY}}
    assert _apply(therapist, uid, key, data).status_code == 200
    assert Result.unscoped.exists()
    assert database_contains(CANARY) == []


def test_only_assessment_versions_and_valid_envelopes(setup: Any) -> None:
    therapist, uid, key = setup
    assert _apply(therapist, uid, key, CALM, test="soap").json()["code"] == "prueba"
    result_uid = uuid.uuid4()
    template = Template.objects.get(key="phq9")
    sealed = client.encrypt_section(key, "rec:otro:1", uid, "historia", 1, {})["sobre"]
    body = {"sobre": sealed, "prueba": template.pk, "version_prueba": 1, "con_alerta": False}
    assert (
        therapist.post(f"/api/expedientes/{uid}/pruebas/{result_uid}", body).json()["code"] == "llave_vieja"
    )


def test_switches_by_organization_and_by_therapist(setup: Any, org: Organization) -> None:
    therapist, uid, key = setup
    org.pruebas_desactivadas = ["gad7"]
    org.save()
    by_key = {p["clave"]: p["activa"] for p in therapist.http.get("/api/pruebas").json()}
    assert by_key == {"phq9": True, "gad7": False, "pcl5": True}
    assert _apply(therapist, uid, key, CALM, test="gad7").json()["code"] == "desactivada"

    url = "/api/pruebas/mis-interruptores"
    assert therapist.post(url, {"desactivadas": ["nada"]}, "put").status_code == 400
    assert therapist.post(url, {"desactivadas": ["phq9", "remota"]}, "put").status_code == 200
    assert therapist.http.get(url).json() == {"desactivadas": ["phq9", "remota"]}
    assert Membership.unscoped.get(user=therapist.user).pruebas_desactivadas == ["phq9", "remota"]
    assert _apply(therapist, uid, key, CALM).json()["code"] == "desactivada"
    assert _apply(therapist, uid, key, CALM, test="pcl5").status_code != 409
    assert AuditEvent.objects.filter(action="pruebas.interruptores").count() == 1


def test_admin_edits_organization_switches(org: Organization, clinician: Any) -> None:
    admin = clinician(Role.ADMIN)
    assert admin.post("/api/org", {"pruebas_desactivadas": ["xyz"]}, "patch").status_code == 400
    response = admin.post("/api/org", {"pruebas_desactivadas": ["pcl5", "remota"]}, "patch")
    assert response.status_code == 200
    assert response.json()["pruebas_desactivadas"] == ["pcl5", "remota"]
    org.refresh_from_db()
    assert org.pruebas_desactivadas == ["pcl5", "remota"]


@pytest.mark.parametrize("role", [Role.SUPERVISOR, Role.RECEPCIONISTA, Role.AUDITOR])
def test_roles_that_cannot_apply(setup: Any, clinician: Any, role: str) -> None:
    _therapist, uid, key = setup
    assert _apply(clinician(role), uid, key, CALM).status_code == 403


def test_dashboard_alert_is_the_latest_result_of_each_test(setup: Any) -> None:
    therapist, uid, key = setup
    risky = uuid.uuid4()
    _apply(therapist, uid, key, RISK, result_uid=risky)
    # Un GAD-7 posterior sin alerta no apaga la del PHQ-9.
    _apply(therapist, uid, key, {"respuestas": {}, "puntajes": {}}, test="gad7")
    alerts = therapist.http.get("/api/tablero").json()["alertas"]
    assert [(a["expediente"], a.get("resultado"), a.get("prueba")) for a in alerts] == [
        (str(uid), str(risky), "phq9")
    ]
    assert alerts[0]["paciente_nombre"] == "Ana Prueba"
    # Un PHQ-9 nuevo sin alerta sí la apaga.
    _apply(therapist, uid, key, CALM)
    assert therapist.http.get("/api/tablero").json()["alertas"] == []
