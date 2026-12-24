import uuid
from collections.abc import Callable
from typing import Any

import pytest
from django.core.management import call_command
from django.http import HttpRequest, HttpResponse
from django.test import Client
from django.urls import URLPattern, URLResolver, include, path
from ninja import NinjaAPI, Router

from apps.accounts.models import User
from apps.orgs.checks import undeclared_views
from apps.orgs.models import Membership, Organization, Role
from apps.orgs.permissions import MATRIX, can, public, requires
from apps.patients.models import Patient
from apps.patients.services import set_data
from tests.conftest import post

A, T, R, S, AU = Role.ADMIN, Role.TERAPEUTA, Role.RECEPCIONISTA, Role.SUPERVISOR, Role.AUDITOR
ROLES = [A, T, R, S, AU]

# Escrita a mano a propósito: si alguien cambia MATRIX, esta prueba lo obliga a revisarlo.
EXPECTED: dict[str, set[Role]] = {
    "org.ver": {A, T, R, S, AU},
    "org.editar": {A},
    "miembros.ver": {A, S, AU},
    "miembros.invitar": {A},
    "miembros.editar": {A},
    "consultorios.ver": {A, T, R, S, AU},
    "consultorios.editar": {A},
    "bitacora.ver": {A, AU},
    "clinica.llaves": {A, T, S},
    "pacientes.ver": {A, T, R},
    "pacientes.editar": {A, T, R},
    "pacientes.archivar": {A, T},
    "pacientes.bloquear": {A},
    "expedientes.ver": {A, T, S},
    "expedientes.editar": {A, T, S},
    "expedientes.compartir": {A, T},
    "expedientes.reasignar": {A},
    "catalogos.ver": {A, T, S},
    "plantillas.ver": {A, T, S},
    "plantillas.editar": {A, T},
    "pruebas.ver": {A, T, S},
    "pruebas.aplicar": {A, T},
    "agenda.ver": {A, T, R},
    "agenda.editar": {A, T, R},
    "agenda.configurar": {A},
    "agenda.disponibilidad": {A, T},
    "respaldos.gestionar": {A},
    "avisos.configurar": {A},
    "pagos.ver": {A, T, R},
    "pagos.registrar": {A, T, R},
    "pagos.anular": {A},
    "finanzas.ver": {A, T, AU},
    "finanzas.gastos": {A, T},
    "finanzas.comparar": {A},
    "panel.usar": {A, T, R, AU},
    "exportar": {A, T},
    "exportar.aprobar": {A},
    "importar": {A},
    "ia.configurar": {A},
    "ia.usar": {A, T, S},
}


def test_matrix_has_exactly_the_expected_actions() -> None:
    assert set(MATRIX) == set(EXPECTED)


@pytest.mark.parametrize("action", sorted(EXPECTED))
@pytest.mark.parametrize("role", ROLES)
def test_matrix(role: Role, action: str) -> None:
    assert can(role, action) is (role in EXPECTED[action])


# Una petición representativa por acción, para probar que la API aplica la matriz.
def _request(action: str, member: Membership, patient_id: int) -> tuple[str, str, dict[str, Any]]:
    requests: dict[str, tuple[str, str, dict[str, Any]]] = {
        "pacientes.ver": ("get", "/api/pacientes", {}),
        "pacientes.editar": ("post", "/api/pacientes", {"nombres": "A", "apellidos": "B"}),
        "pacientes.archivar": ("post", f"/api/pacientes/{patient_id}/archivar", {}),
        "pacientes.bloquear": ("post", f"/api/pacientes/{patient_id}/bloquear", {}),
        "expedientes.ver": ("get", "/api/expedientes", {}),
        "expedientes.editar": (
            "post",
            "/api/expedientes",
            {"pacientes": [], "record_uid": str(uuid.uuid4()), "entregas": {}},
        ),
        "expedientes.compartir": ("get", "/api/crypto/publicas", {}),
        "catalogos.ver": ("get", "/api/catalogos/cie", {}),
        "plantillas.ver": ("get", "/api/plantillas", {}),
        "plantillas.editar": ("post", "/api/plantillas", {"fuente": "x"}),
        "pruebas.ver": ("get", "/api/pruebas", {}),
        "pruebas.aplicar": (
            "post",
            f"/api/expedientes/{uuid.uuid4()}/pruebas/{uuid.uuid4()}",
            {"sobre": "x", "prueba": 1, "version_prueba": 1, "con_alerta": False},
        ),
        "agenda.ver": ("get", "/api/agenda/tipos", {}),
        "agenda.editar": (
            "post",
            "/api/agenda/citas",
            {"terapeuta": member.user_id, "paciente": patient_id, "tipo": 1, "inicio": "2026-11-02T10:00"},
        ),
        "agenda.configurar": (
            "post",
            "/api/agenda/tipos",
            {"nombre": "x", "duracion": 50, "precio": "1", "color": "#000000"},
        ),
        "agenda.disponibilidad": ("put", f"/api/agenda/disponibilidad/{member.user_id}", {"reglas": []}),
        "expedientes.reasignar": ("get", f"/api/expedientes/{uuid.uuid4()}/copia", {}),
        "org.ver": ("get", "/api/org", {}),
        "org.editar": ("patch", "/api/org", {"nombre": "Otra"}),
        "miembros.ver": ("get", "/api/org/miembros", {}),
        "miembros.invitar": ("post", "/api/org/invitaciones", {"email": "x@ejemplo.mx", "rol": "terapeuta"}),
        "miembros.editar": ("patch", f"/api/org/miembros/{member.pk}", {"rol": member.role}),
        "consultorios.ver": ("get", "/api/org/consultorios", {}),
        "consultorios.editar": ("post", "/api/org/consultorios", {"nombre": "Centro"}),
        "bitacora.ver": ("get", "/api/bitacora", {}),
        "respaldos.gestionar": ("get", "/api/respaldos", {}),
        "avisos.configurar": ("get", "/api/avisos", {}),
        "ia.configurar": ("get", "/api/ia", {}),
        "ia.usar": ("get", "/api/ia/estado", {}),
        "pagos.ver": ("get", f"/api/agenda/citas/{uuid.uuid4()}/pagos", {}),
        "pagos.registrar": (
            "post",
            f"/api/agenda/citas/{uuid.uuid4()}/pagos",
            {"monto": "1", "tipo": "pago", "metodo": "otro"},
        ),
        "pagos.anular": ("post", f"/api/agenda/pagos/{uuid.uuid4()}/anular", {}),
        "finanzas.ver": ("get", "/api/finanzas/gastos?desde=2026-11-01&hasta=2026-12-01", {}),
        "panel.usar": ("get", "/api/panel", {}),
        "exportar": ("post", "/api/exportaciones", {"tipo": "paquete"}),
        "exportar.aprobar": ("post", f"/api/exportaciones/{uuid.uuid4()}/aprobar", {}),  # pasa y da 404
        "importar": ("post", f"/api/importaciones/{uuid.uuid4()}/terminar", {}),  # pasa y da 404
        "finanzas.gastos": (
            "post",
            "/api/finanzas/gastos",
            {"concepto": "Luz", "categoria": "servicios", "monto": "1", "fecha": "2026-11-01"},
        ),
    }
    return requests[action]


# "clinica.llaves" no protege un endpoint: decide quién recibe llaves (tests/crypto/test_roles.py).
# "finanzas.comparar" tampoco: decide si el resumen trae el desglose por terapeuta (tests/finance).
HTTP_ACTIONS = sorted(set(EXPECTED) - {"clinica.llaves", "finanzas.comparar"})


@pytest.mark.parametrize("action", HTTP_ACTIONS)
@pytest.mark.parametrize("role", ROLES)
def test_api_enforces_matrix(
    role: Role,
    action: str,
    make_org: Callable[..., Organization],
    make_member: Callable[..., User],
    login_as: Callable[[User], Client],
) -> None:
    org = make_org(mode=Organization.Mode.MULTI)
    user = make_member(org, role)
    patient = Patient(organization=org)
    set_data(patient, {"nombres": "A", "apellidos": "B"})
    patient.save()
    method, url, body = _request(action, Membership.unscoped.get(user=user), patient.pk)
    response = post(login_as(user), url, body, method)
    if role in EXPECTED[action]:
        # Pasa el permiso; lo que responda después (200, o 400 por un cuerpo vacío) ya no es de la matriz.
        assert response.status_code not in (401, 403), response.content
    else:
        assert response.status_code == 403
        assert response.json()["code"] == "sin_permiso"


@pytest.mark.django_db
def test_anonymous_gets_401(client: Client) -> None:
    response = client.get("/api/org")
    assert response.status_code == 401
    assert response.json()["code"] == "no_autenticado"


def test_user_without_membership_is_denied(login_as: Callable[[User], Client]) -> None:
    user = User.objects.create_user("sin-org@ejemplo.mx", "x")
    assert login_as(user).get("/api/org").status_code == 403


def test_denial_is_audited(
    make_org: Callable[..., Organization],
    make_member: Callable[..., User],
    login_as: Callable[[User], Client],
) -> None:
    from apps.audit.models import AuditEvent

    user = make_member(make_org(), Role.RECEPCIONISTA)
    login_as(user).get("/api/bitacora")
    event = AuditEvent.objects.get(action="permiso.denegado")
    assert event.actor_id == user.pk
    assert event.data == {"accion": "bitacora.ver"}


@pytest.mark.django_db
def test_csrf_is_required_on_unsafe_methods() -> None:
    client = Client(enforce_csrf_checks=True)
    response = post(client, "/api/auth/login", {"email": "a@b.mx", "password": "x"})
    assert response.status_code == 403
    assert response.json()["code"] == "csrf"
    client.get("/api/auth/csrf")
    token = client.cookies["csrftoken"].value
    response = client.post(
        "/api/auth/login",
        {"email": "a@b.mx", "password": "x"},
        content_type="application/json",
        HTTP_X_CSRFTOKEN=token,
    )
    assert response.status_code == 401


def test_unknown_action_fails_at_import() -> None:
    with pytest.raises(KeyError):
        requires("no.existe")


def test_check_reports_views_without_permission() -> None:
    api = NinjaAPI(urls_namespace="prueba")
    router = Router()

    @router.get("/ok")
    @public
    def ok(request: HttpRequest) -> dict[str, str]:
        return {}

    @router.get("/olvidada")
    def forgotten(request: HttpRequest) -> dict[str, str]:
        return {}

    api.add_router("/r", router)

    def plain(request: HttpRequest) -> HttpResponse:
        return HttpResponse()

    patterns: list[URLPattern | URLResolver] = [
        path("prueba/", api.urls),
        path("suelta", plain),
        path("anidada/", include([path("hoja", plain)])),
    ]
    assert undeclared_views([api], patterns) == [
        "prueba:tests.orgs.test_permissions.forgotten",
        "suelta",
        "hoja",
    ]


def test_project_declares_every_view() -> None:
    call_command("check", fail_level="ERROR")
