from collections.abc import Callable
from datetime import timedelta

import pytest
from django.test import Client
from django.utils import timezone

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.audit.services import broken_event
from apps.crypto.models import OrgKeyGrant
from apps.orgs.api import ORG_FIELDS, OrgPatch
from apps.orgs.models import Invitation, Location, Membership, Organization, Role
from tests.conftest import PASSWORD, make_bundle, post


def test_org_fields_cubre_orgpatch_y_atributos_reales() -> None:
    # Un campo de OrgPatch sin entrada daría 500; un atributo mal escrito se perdería sin error al guardar.
    assert set(ORG_FIELDS) == set(OrgPatch.model_fields)
    for attr, _clean in ORG_FIELDS.values():
        Organization._meta.get_field(attr)  # FieldDoesNotExist si no es un campo del modelo


@pytest.fixture
def org(make_org: Callable[..., Organization]) -> Organization:
    return make_org(mode=Organization.Mode.MULTI)


@pytest.fixture
def admin(org: Organization, make_member: Callable[..., User], login_as: Callable[[User], Client]) -> Client:
    return login_as(make_member(org))


def test_update_org_and_mode_rules(
    org: Organization, admin: Client, make_member: Callable[..., User]
) -> None:
    make_member(org, Role.TERAPEUTA)
    assert post(admin, "/api/org", {"modo": "mono"}, "patch").status_code == 409
    body = {"nombre": "Clínica Sintética", "requiere_2fa": True, "propiedad": "therapist"}
    response = post(admin, "/api/org", body, "patch")
    assert response.json() == {
        "id": org.pk,
        "nombre": "Clínica Sintética",
        "modo": "multi",
        "requiere_2fa": True,
        "propiedad": "therapist",
        "zona_horaria": "America/Mexico_City",
        "pruebas_desactivadas": [],
        "reservas": "",
        "cancelacion_horas": 24,
        "reservas_meses": 3,
        "dominios": [],
        "altcha": False,
        "color": "",
        "logo": False,
        "url_publica": "",
    }
    assert admin.get("/api/org").json()["code"] == "2fa_requerida"  # aplica de inmediato
    assert AuditEvent.objects.filter(action="org.editar", organization_id=org.pk).count() == 1


def test_invitations_need_multi_mode(
    make_org: Callable[..., Organization], make_member: Callable[..., User]
) -> None:
    client = Client()
    client.force_login(make_member(make_org()))
    response = post(client, "/api/org/invitaciones", {"email": "a@ejemplo.mx", "rol": "terapeuta"})
    assert response.status_code == 409


def test_invitation_creates_user_once(org: Organization, admin: Client) -> None:
    token = post(admin, "/api/org/invitaciones", {"email": "Nueva@Ejemplo.mx", "rol": "terapeuta"}).json()[
        "token"
    ]
    assert token not in Invitation.unscoped.get().token_hash
    url = "/api/org/invitaciones/aceptar"
    bundle, _recovery = make_bundle()
    body = {"token": token, "llaves": bundle, "nombre": "N"}
    bad = post(Client(), url, {**body, "cedula": "1234567", "llaves": {**bundle, "publica": "corta"}})
    assert (bad.status_code, bad.json()["code"]) == (400, "llaves")
    assert post(Client(), url, {**body, "cedula": "1234567", "llaves": {"acceso": "x"}}).status_code == 400
    assert not User.objects.filter(email="nueva@ejemplo.mx").exists()  # nada queda a medias
    # Terapeuta: la cédula es obligatoria y queda fija desde aquí.
    assert post(Client(), url, body).json()["code"] == "cedula"
    assert post(Client(), url, {**body, "nombre": "", "cedula": "1234567"}).json()["code"] == "nombre"
    assert post(Client(), url, {**body, "cedula": "1234567"}).status_code == 200
    member = Membership.unscoped.get(user__email="nueva@ejemplo.mx")
    assert (member.organization_id, member.role) == (org.pk, Role.TERAPEUTA)
    # Modo estándar: recibe la llave de organización al entrar; el servidor solo vio la llave de acceso.
    assert OrgKeyGrant.unscoped.filter(user=member.user).exists()
    assert member.user.check_password(bundle["acceso"])
    assert (member.user.full_name, member.user.professional_id) == ("N", "1234567")
    assert post(Client(), url, {"token": token, "llaves": bundle}).status_code == 404


def test_receptionist_joins_without_professional_id(org: Organization, admin: Client) -> None:
    token = post(admin, "/api/org/invitaciones", {"email": "r@ejemplo.mx", "rol": "recepcionista"}).json()[
        "token"
    ]
    body = {"token": token, "llaves": make_bundle()[0], "nombre": "Rita"}
    assert post(Client(), "/api/org/invitaciones/aceptar", body).status_code == 200
    assert User.objects.get(email="r@ejemplo.mx").professional_id == ""


def test_invitation_for_existing_user_requires_their_password(
    org: Organization, admin: Client, make_org: Callable[..., Organization], make_member: Callable[..., User]
) -> None:
    other = make_member(make_org())
    token = post(admin, "/api/org/invitaciones", {"email": other.email, "rol": "terapeuta"}).json()["token"]
    url = "/api/org/invitaciones/aceptar"
    assert post(Client(), url, {"token": token, "acceso": "mala"}).status_code == 401
    assert post(Client(), url, {"token": token, "acceso": PASSWORD}).status_code == 200
    assert Membership.unscoped.filter(user=other, organization=org).exists()


def test_existing_member_and_expired_invitations(org: Organization, admin: Client) -> None:
    member = Membership.unscoped.get(organization=org)
    token = post(admin, "/api/org/invitaciones", {"email": member.user.email, "rol": "auditor"}).json()[
        "token"
    ]
    url = "/api/org/invitaciones/aceptar"
    assert post(Client(), url, {"token": token, "acceso": PASSWORD}).status_code == 409
    Invitation.unscoped.update(expires_at=timezone.now() - timedelta(seconds=1))
    token = post(admin, "/api/org/invitaciones", {"email": "x@ejemplo.mx", "rol": "auditor"}).json()["token"]
    Invitation.unscoped.update(expires_at=timezone.now() - timedelta(seconds=1))
    assert post(Client(), url, {"token": token, "llaves": make_bundle()[0]}).status_code == 404


def test_last_admin_cannot_be_demoted_or_removed(
    org: Organization, admin: Client, make_member: Callable[..., User]
) -> None:
    me = Membership.unscoped.get(organization=org, role=Role.ADMIN)
    assert post(admin, f"/api/org/miembros/{me.pk}", {"rol": "terapeuta"}, "patch").status_code == 409
    assert admin.delete(f"/api/org/miembros/{me.pk}").status_code == 409
    other = Membership.unscoped.get(user=make_member(org, Role.TERAPEUTA))
    assert (
        post(admin, f"/api/org/miembros/{other.pk}", {"rol": "supervisor"}, "patch").json()["rol"]
        == "supervisor"
    )
    listed = admin.get("/api/org/miembros").json()
    assert [m["rol"] for m in listed] == ["admin", "supervisor"]
    assert listed[1]["usuario"] == other.user_id  # para cruzarlo con huellas y la bitácora
    assert admin.delete(f"/api/org/miembros/{other.pk}").status_code == 200
    assert not Membership.unscoped.filter(pk=other.pk).exists()


def test_locations_and_rooms_crud(org: Organization, admin: Client) -> None:
    loc = post(admin, "/api/org/consultorios", {"nombre": "Centro", "direccion": "Calle 1"}).json()
    loc = post(admin, f"/api/org/consultorios/{loc['id']}", {"direccion": "Calle 2"}, "patch").json()
    assert (loc["nombre"], loc["direccion"]) == ("Centro", "Calle 2")
    room = post(admin, f"/api/org/consultorios/{loc['id']}/salas", {"nombre": "Sala 1"}).json()
    assert (
        post(admin, f"/api/org/salas/{room['id']}", {"nombre": "Sala A"}, "patch").json()["nombre"]
        == "Sala A"
    )
    assert admin.get("/api/org/consultorios").json()[0]["salas"] == [{"id": room["id"], "nombre": "Sala A"}]
    assert admin.delete(f"/api/org/salas/{room['id']}").status_code == 200
    assert admin.delete(f"/api/org/consultorios/{loc['id']}").status_code == 200
    assert not Location.unscoped.exists()
    actions = set(AuditEvent.objects.values_list("action", flat=True))
    assert {
        "consultorios.alta",
        "consultorios.editar",
        "consultorios.baja",
        "salas.alta",
        "salas.baja",
    } <= actions
    assert broken_event() is None


def test_audit_list_is_paginated_and_newest_first(org: Organization, admin: Client) -> None:
    for name in ["A", "B", "C"]:
        post(admin, "/api/org/consultorios", {"nombre": name})
    events = admin.get("/api/bitacora?limit=2").json()
    assert len(events) == 2
    assert events[0]["id"] > events[1]["id"]
    assert admin.get("/api/bitacora?limit=2&offset=2").json()[0]["id"] < events[1]["id"]


def test_invitation_preview_says_who_and_where(
    org: Organization, admin: Client, make_org: Callable[..., Organization], make_member: Callable[..., User]
) -> None:
    """La pantalla de aceptar necesita saber el correo y si ya hay cuenta (para pedir la
    contraseña de siempre o una nueva). Solo con el token, que es el secreto."""
    token = post(admin, "/api/org/invitaciones", {"email": "Nueva@Ejemplo.mx", "rol": "terapeuta"}).json()[
        "token"
    ]
    preview = Client().get(f"/api/org/invitaciones/{token}").json()
    assert preview == {
        "email": "nueva@ejemplo.mx",
        "organizacion": org.name,
        "rol": "terapeuta",
        "tiene_cuenta": False,
    }
    existing = make_member(make_org())
    token2 = post(admin, "/api/org/invitaciones", {"email": existing.email, "rol": "supervisor"}).json()[
        "token"
    ]
    assert Client().get(f"/api/org/invitaciones/{token2}").json()["tiene_cuenta"] is True
    assert Client().get("/api/org/invitaciones/no-existe").status_code == 404
    Invitation.unscoped.update(expires_at=timezone.now() - timedelta(days=1))
    assert Client().get(f"/api/org/invitaciones/{token}").status_code == 404
