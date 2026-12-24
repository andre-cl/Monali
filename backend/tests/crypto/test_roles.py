"""Solo los roles clínicos reciben la llave de organización (MATRIX["clinica.llaves"])."""

from collections.abc import Callable

import pytest
from django.test import Client

from apps.accounts.models import User
from apps.crypto import services
from apps.crypto.models import OrgKey, OrgKeyGrant, RecordKeyGrant
from apps.orgs.models import Membership, Organization, Role
from tests.conftest import make_bundle, post
from tests.crypto_helpers import server_record

pytestmark = pytest.mark.django_db


@pytest.fixture
def org(make_org: Callable[..., Organization]) -> Organization:
    return make_org(mode=Organization.Mode.MULTI)


def _keyed(org: Organization, make_member: Callable[..., User], role: str) -> User:
    user = make_member(org, role)
    services.register_user_keys(user, make_bundle()[0])
    services.grant_org_key(org, user)
    return user


@pytest.mark.parametrize("role", list(Role))
def test_only_clinical_roles_hold_the_org_key(
    org: Organization, make_member: Callable[..., User], role: str
) -> None:
    _keyed(org, make_member, Role.ADMIN)
    user = _keyed(org, make_member, role)
    # Solo quien puede ver expedientes: ni la recepcionista ni el auditor (revisión 1-3, MEDIA-3).
    assert OrgKeyGrant.unscoped.filter(user=user).exists() is (
        role in {Role.ADMIN, Role.TERAPEUTA, Role.SUPERVISOR}
    )


def test_invited_receptionist_gets_no_org_key(org: Organization, make_member: Callable[..., User]) -> None:
    admin = _keyed(org, make_member, Role.ADMIN)
    client = Client()
    client.force_login(admin)
    token = post(
        client, "/api/org/invitaciones", {"email": "recep@ejemplo.mx", "rol": "recepcionista"}
    ).json()
    post(Client(), "/api/org/invitaciones/aceptar", {"token": token["token"], "llaves": make_bundle()[0]})
    assert not OrgKeyGrant.unscoped.filter(user__email="recep@ejemplo.mx").exists()


def test_role_change_grants_or_revokes(org: Organization, make_member: Callable[..., User]) -> None:
    admin = _keyed(org, make_member, Role.ADMIN)
    therapist = _keyed(org, make_member, Role.TERAPEUTA)
    client = Client()
    client.force_login(admin)
    member = Membership.unscoped.get(user=therapist)
    old_key_id = OrgKey.unscoped.get().key_id

    post(client, f"/api/org/miembros/{member.pk}", {"rol": "recepcionista"}, "patch")
    assert not OrgKeyGrant.unscoped.filter(user=therapist).exists()
    assert OrgKey.unscoped.get().key_id != old_key_id  # rotó: la llave que tuvo ya no sirve

    post(client, f"/api/org/miembros/{member.pk}", {"rol": "supervisor"}, "patch")
    assert OrgKeyGrant.unscoped.filter(user=therapist).exists()
    with pytest.raises(ValueError, match="rol clínico"):
        services.revoke_org_access(org, therapist)


def test_standard_mode_refuses_a_client_rotation(org: Organization, make_member: Callable[..., User]) -> None:
    admin = _keyed(org, make_member, Role.ADMIN)
    client = Client()
    client.force_login(admin)
    response = post(client, "/api/crypto/org/rotar", {"key_id": services.new_org_key_id(org)})
    assert response.status_code == 400
    assert OrgKey.unscoped.get().server_env is not None  # la organización no quedó a medias


def test_therapist_moved_to_auditor_loses_every_key(
    org: Organization, make_member: Callable[..., User]
) -> None:
    admin = _keyed(org, make_member, Role.ADMIN)
    therapist = _keyed(org, make_member, Role.TERAPEUTA)
    server_record(org, grant_to=[therapist])
    client = Client()
    client.force_login(admin)
    member = Membership.unscoped.get(user=therapist)
    post(client, f"/api/org/miembros/{member.pk}", {"rol": "auditor"}, "patch")
    assert not OrgKeyGrant.unscoped.filter(user=therapist).exists()
    assert not RecordKeyGrant.unscoped.filter(user=therapist).exists()


def test_migrate_takes_keys_from_roles_that_no_longer_have_them(
    org: Organization, make_member: Callable[..., User]
) -> None:
    """Un auditor de antes de la revisión 1-3 conserva sus entregas hasta el siguiente migrate."""
    _keyed(org, make_member, Role.ADMIN)
    old_auditor = _keyed(org, make_member, Role.TERAPEUTA)
    server_record(org, grant_to=[old_auditor])
    Membership.unscoped.filter(user=old_auditor).update(role=Role.AUDITOR)  # como antes del cambio
    services.revoke_unentitled_keys()
    assert not OrgKeyGrant.unscoped.filter(user=old_auditor).exists()
    assert not RecordKeyGrant.unscoped.filter(user=old_auditor).exists()
    services.revoke_unentitled_keys()  # sin nada pendiente, no hace nada
