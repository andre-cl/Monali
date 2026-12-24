from collections.abc import Callable

import pytest
from django.test import Client
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from apps.accounts.models import User
from apps.audit.services import record
from apps.orgs.models import Location, Organization, Room
from apps.orgs.scope import NoActiveOrganizationError, activate
from tests.conftest import post

names = st.lists(
    st.text(st.characters(codec="utf-8", exclude_categories=["Cs", "Cc"]), min_size=1, max_size=30),
    min_size=1,
    max_size=4,
)


@pytest.mark.django_db
def test_scoped_manager_fails_closed_without_active_org() -> None:
    with pytest.raises(NoActiveOrganizationError):
        list(Location.objects.all())


@settings(max_examples=20, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(names_a=names, names_b=names)
def test_org_a_never_sees_org_b(
    names_a: list[str],
    names_b: list[str],
    make_org: Callable[..., Organization],
    make_member: Callable[..., User],
    login_as: Callable[[User], Client],
) -> None:
    org_a, org_b = make_org(), make_org()
    admin_a = make_member(org_a)
    for name in names_a:
        Location.unscoped.create(organization=org_a, name=name)
    b_locations = [Location.unscoped.create(organization=org_b, name=name) for name in names_b]
    b_rooms = [Room.unscoped.create(organization=org_b, location=loc, name="Sala") for loc in b_locations]
    record("prueba.b", organization_id=org_b.pk)

    with activate(org_a.pk):
        assert {loc.organization_id for loc in Location.objects.all()} == {org_a.pk}

    client = login_as(admin_a)
    listed = client.get("/api/org/consultorios").json()
    assert {item["id"] for item in listed}.isdisjoint({loc.pk for loc in b_locations})
    assert all(event["action"] != "prueba.b" for event in client.get("/api/bitacora?limit=200").json())
    for loc in b_locations:
        assert post(client, f"/api/org/consultorios/{loc.pk}", {"nombre": "x"}, "patch").status_code == 404
        assert client.delete(f"/api/org/consultorios/{loc.pk}").status_code == 404
        assert post(client, f"/api/org/consultorios/{loc.pk}/salas", {"nombre": "x"}).status_code == 404
    for room in b_rooms:
        assert post(client, f"/api/org/salas/{room.pk}", {"nombre": "x"}, "patch").status_code == 404
        assert client.delete(f"/api/org/salas/{room.pk}").status_code == 404
    assert Location.unscoped.filter(organization=org_b).count() >= len(b_locations)
