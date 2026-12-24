"""Exportación (fase 12a): el servidor entrega capa A y sobres; el navegador arma el archivo."""

# ruff: noqa: F811  (los fixtures importados se reciben como argumentos)

import uuid
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from django.test import Client
from django.utils import timezone

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.orgs.models import Role
from apps.orgs.permissions import MATRIX
from apps.transfers.models import Export
from tests.conftest import post
from tests.finance.conftest import clinica, keys  # noqa: F401 (fixture)
from tests.records.conftest import Clinician, clinician, org, patient  # noqa: F401 (fixtures)
from tests.records.test_api import _create, _write
from tests.records.test_notes import SOAP_OK, _save, _sign
from tests.scheduling.conftest import Agenda

pytestmark = pytest.mark.django_db

URL = "/api/exportaciones"
CANARY = "CANARIO-7731"


def _start(http: Client, tipo: str = "paquete") -> str:
    """Crea una exportación y, si quedó pendiente (12b), la da por aprobada: aquí se prueba la salida."""
    response = post(http, URL, {"tipo": tipo})
    assert response.status_code == 200, response.content
    uid = str(response.json()["uid"])
    if not response.json()["aprobada"]:
        Export.unscoped.filter(uid=uid).update(approved_at=timezone.now())
    return uid


@pytest.mark.parametrize(
    ("role", "allowed"),
    [
        (Role.ADMIN, True),
        (Role.TERAPEUTA, True),
        (Role.RECEPCIONISTA, False),
        (Role.SUPERVISOR, False),
        (Role.AUDITOR, False),
    ],
)
def test_permisos_por_rol(
    role: str,
    allowed: bool,
    clinica: Agenda,
    make_member: Callable[..., User],
    login_as: Callable[[User], Client],
) -> None:
    http = login_as(make_member(clinica.org, role))
    response = post(http, URL, {"tipo": "paquete"})
    assert (response.status_code == 200) is allowed
    if not allowed:
        assert AuditEvent.objects.filter(action="permiso.denegado").exists()


def test_exportar_no_da_mas_de_lo_que_ya_se_lee() -> None:
    lectura = ("pacientes.ver", "agenda.ver", "pagos.ver", "finanzas.ver", "expedientes.ver")
    for action in lectura:
        assert MATRIX["exportar"] <= MATRIX[action], action


def test_crear_queda_en_la_bitacora_y_se_autoaprueba(
    clinica: Agenda,
    login_as: Callable[[User], Client],
) -> None:
    # Multiusuario, pero quien pide es el único admin: no hay otra persona que apruebe.
    response = post(login_as(clinica.admin), URL, {"tipo": "abierta"})
    assert response.json()["aprobada"] is True
    uid = str(response.json()["uid"])
    export = Export.unscoped.get(uid=uid)
    assert export.approved_by_id == clinica.admin.pk and export.approved_at is not None
    assert export.expires_at > timezone.now()
    event = AuditEvent.objects.get(action="exportacion.crear")
    assert event.data == {"exportacion": uid, "tipo": "abierta", "autoaprobada": True}
    assert post(login_as(clinica.admin), URL, {"tipo": "otro"}).status_code == 422


def test_capa_a_del_admin_trae_todo(clinica: Agenda, login_as: Callable[[User], Client]) -> None:
    http = login_as(clinica.admin)
    uid = _start(http)
    out = http.get(f"{URL}/{uid}/capa-a").json()
    assert {p["nombres"] for p in out["pacientes"]} == {"Ana", "Beto", "Caro", "Dani"}
    assert len(out["citas"]) == 7  # sin límite de 62 días: incluye la de octubre
    assert len(out["pagos"]) == 5 and all(p["cita"] for p in out["pagos"])
    assert len(out["gastos"]) == 3
    assert {t["nombre"] for t in out["tipos"]} == {"Sesión", "En línea"}
    event = AuditEvent.objects.get(action="exportacion.capa_a")
    assert event.data == {
        "exportacion": uid,
        "pacientes": 4,
        "citas": 7,
        "pagos": 5,
        "gastos": 3,
    }


def test_capa_a_del_terapeuta_solo_lo_suyo(clinica: Agenda, login_as: Callable[[User], Client]) -> None:
    t0, _t1 = clinica.therapists
    http = login_as(t0)
    out = http.get(f"{URL}/{_start(http)}/capa-a").json()
    assert {c["terapeuta"] for c in out["citas"]} == {t0.pk}
    assert [g["monto"] for g in out["gastos"]] == ["450.00"]
    assert len(out["pagos"]) == 4  # los de sus dos citas cobradas (uno anulado)


def test_exportacion_ajena_caducada_o_sin_aprobar(
    clinica: Agenda,
    login_as: Callable[[User], Client],
) -> None:
    t0, t1 = clinica.therapists
    uid = _start(login_as(t0))
    assert login_as(t1).get(f"{URL}/{uid}/capa-a").status_code == 403
    assert login_as(t1).get(f"{URL}/{uid}/expedientes").status_code == 403
    Export.unscoped.filter(uid=uid).update(approved_at=None)
    assert login_as(t0).get(f"{URL}/{uid}/capa-a").status_code == 403
    Export.unscoped.filter(uid=uid).update(
        approved_at=timezone.now(), expires_at=timezone.now() - timedelta(1)
    )
    assert login_as(t0).get(f"{URL}/{uid}/capa-a").status_code == 410
    assert login_as(t0).get(f"{URL}/{uuid.uuid4()}/capa-a").status_code == 404


def test_expedientes_solo_sobres_y_solo_los_mios(org: Any, clinician: Any, patient: Any) -> None:
    yo, otra = clinician(), clinician()
    uid, key = _create(yo, org, [patient("Ana")])
    _write(yo, uid, key, "historia", 1, {"motivo": CANARY})
    _write(yo, uid, key, "historia", 2, {"motivo": CANARY + " 2"})
    nota = uuid.uuid4()
    _save(yo, uid, key, nota, 1, SOAP_OK, complete=True)
    assert _sign(yo, uid, nota, 1).status_code == 200
    _create(otra, org, [patient("Beto")])  # sin entrega para mí

    export = _start(yo.http)
    out = yo.http.get(f"{URL}/{export}/expedientes").json()
    assert out["siguiente"] is None
    [exp] = out["expedientes"]
    assert exp["uid"] == str(uid)
    assert [h["version"] for h in exp["historial"]] == [1, 2]  # todas las versiones, no solo la última
    assert exp["llaves"] and exp["secciones"]["historia"]["version"] == 2
    [n] = exp["notas"]
    assert n["firmada"] and n["firma_autor"] and n["autor_firma_publica"]
    assert exp["pruebas"] == [] and exp["consentimientos"] == [] and exp["tareas"] == []
    assert CANARY not in str(out)
    assert not {"motivo", "subjetivo", "plan"} & keys(out)
    event = AuditEvent.objects.get(action="exportacion.expedientes")
    assert event.data == {"exportacion": export, "expedientes": [str(uid)]}


def test_expedientes_paginados(org: Any, clinician: Any, patient: Any, monkeypatch: Any) -> None:
    from apps.transfers import exports

    monkeypatch.setattr(exports, "PAGE", 2)
    yo: Clinician = clinician()
    uids = {str(_create(yo, org, [patient()])[0]) for _i in range(3)}
    export = _start(yo.http)
    first = yo.http.get(f"{URL}/{export}/expedientes").json()
    assert len(first["expedientes"]) == 2 and first["siguiente"]
    second = yo.http.get(f"{URL}/{export}/expedientes", {"despues": first["siguiente"]}).json()
    assert second["siguiente"] is None
    assert {e["uid"] for e in first["expedientes"] + second["expedientes"]} == uids


# Fase 12b: en multiusuario aprueba otro admin; nadie aprueba la suya.


def _pedir(http: Client) -> str:
    response = post(http, URL, {"tipo": "paquete"})
    assert response.status_code == 200 and response.json()["aprobada"] is False, response.content
    return str(response.json()["uid"])


def _aprobar(http: Client, uid: str) -> Any:
    return post(http, f"{URL}/{uid}/aprobar")


def test_nadie_aprueba_su_propia_exportacion(
    clinica: Agenda,
    make_member: Callable[..., User],
    login_as: Callable[[User], Client],
) -> None:
    otro = make_member(clinica.org, Role.ADMIN)
    yo = login_as(clinica.admin)
    uid = _pedir(yo)
    assert AuditEvent.objects.get(action="exportacion.crear").data["autoaprobada"] is False
    assert yo.get(f"{URL}/{uid}/capa-a").status_code == 403  # pendiente: no sale nada
    assert _aprobar(yo, uid).status_code == 403
    assert Export.unscoped.get(uid=uid).approved_at is None
    assert not AuditEvent.objects.filter(action="exportacion.aprobar").exists()

    assert _aprobar(login_as(otro), uid).status_code == 200
    export = Export.unscoped.get(uid=uid)
    assert export.approved_by_id == otro.pk
    assert timedelta(minutes=59) < export.expires_at - timezone.now() <= timedelta(hours=1)
    event = AuditEvent.objects.get(action="exportacion.aprobar")
    assert event.data == {"exportacion": uid, "solicito": clinica.admin.pk}
    assert yo.get(f"{URL}/{uid}/capa-a").status_code == 200
    assert login_as(otro).get(f"{URL}/{uid}/capa-a").status_code == 403  # aprobar no da los datos
    assert _aprobar(login_as(otro), uid).status_code == 409


def test_terapeuta_pide_y_el_admin_aprueba(clinica: Agenda, login_as: Callable[[User], Client]) -> None:
    t0, t1 = clinica.therapists
    uid = _pedir(login_as(t0))
    assert _aprobar(login_as(t1), uid).status_code == 403  # un terapeuta no aprueba
    assert AuditEvent.objects.filter(action="permiso.denegado").exists()
    admin = login_as(clinica.admin)
    listado = admin.get(URL).json()
    assert [e["uid"] for e in listado["por_aprobar"]] == [uid]
    assert listado["por_aprobar"][0]["solicito"] == t0.full_name
    assert login_as(t1).get(URL).json() == {"mias": [], "por_aprobar": []}
    assert _aprobar(admin, uid).status_code == 200
    assert admin.get(URL).json()["por_aprobar"] == []
    [mia] = login_as(t0).get(URL).json()["mias"]
    assert mia["uid"] == uid and mia["aprobada"] is True and mia["tipo"] == "paquete"


def test_pendiente_caducada_ya_no_se_aprueba(clinica: Agenda, login_as: Callable[[User], Client]) -> None:
    t0, _t1 = clinica.therapists
    uid = _pedir(login_as(t0))
    pendiente = Export.unscoped.get(uid=uid)
    assert timedelta(hours=23) < pendiente.expires_at - timezone.now() <= timedelta(hours=24)
    Export.unscoped.filter(uid=uid).update(expires_at=timezone.now() - timedelta(1))
    admin = login_as(clinica.admin)
    assert _aprobar(admin, uid).status_code == 410
    assert admin.get(URL).json()["por_aprobar"] == []
    assert _aprobar(admin, str(uuid.uuid4())).status_code == 404


def test_monousuario_se_autoaprueba(
    make_org: Callable[..., Any],
    make_member: Callable[..., User],
    login_as: Callable[[User], Client],
) -> None:
    from apps.orgs.models import Organization

    org = make_org(mode=Organization.Mode.MONO)
    make_member(org, Role.ADMIN)
    response = post(login_as(make_member(org, Role.TERAPEUTA)), URL, {"tipo": "abierta"})
    assert response.json()["aprobada"] is True


def test_un_admin_inactivo_no_cuenta_para_aprobar(
    clinica: Agenda,
    make_member: Callable[..., User],
    login_as: Callable[[User], Client],
) -> None:
    otro = make_member(clinica.org, Role.ADMIN)
    otro.is_active = False
    otro.save()
    assert post(login_as(clinica.admin), URL, {"tipo": "paquete"}).json()["aprobada"] is True


def test_aprobar_solo_lo_tienen_quienes_exportan() -> None:
    assert MATRIX["exportar.aprobar"] <= MATRIX["exportar"]
    assert MATRIX["exportar.aprobar"] == {Role.ADMIN}
