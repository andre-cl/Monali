"""Filtros de la bitácora: persona, tipo de acción y rango de fechas (en la zona de la organización)."""

from collections.abc import Callable
from datetime import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from django.test import Client

from apps.accounts.models import User
from apps.audit.services import record
from apps.orgs.models import Organization

MX = ZoneInfo("America/Mexico_City")


@pytest.fixture
def org(make_org: Callable[..., Organization]) -> Organization:
    return make_org(time_zone="America/Mexico_City")


def _at(when: datetime, action: str, org: Organization, actor: User) -> None:
    with patch("apps.audit.services.timezone.now", return_value=when):
        record(action, organization_id=org.pk, actor_id=actor.pk)


def _actions(client: Client, query: str) -> list[str]:
    response = client.get(f"/api/bitacora?{query}")
    assert response.status_code == 200, response.content
    return [e["action"] for e in response.json()]


@pytest.fixture
def admin_and_events(
    org: Organization, make_member: Callable[..., User], login_as: Callable[[User], Client]
) -> tuple[Client, User, User]:
    admin, other = make_member(org), make_member(org)
    _at(datetime(2026, 3, 1, 23, 30, tzinfo=MX), "pacientes.ver", org, admin)
    _at(datetime(2026, 3, 2, 10, 0, tzinfo=MX), "pacientes.alta", org, other)
    _at(datetime(2026, 3, 3, 0, 30, tzinfo=MX), "auth.login", org, admin)
    return login_as(admin), admin, other


def test_filters_by_person(admin_and_events: tuple[Client, User, User]) -> None:
    client, _, other = admin_and_events
    assert _actions(client, f"actor={other.pk}") == ["pacientes.alta"]


def test_filters_by_kind_or_exact_action(admin_and_events: tuple[Client, User, User]) -> None:
    client, _, _ = admin_and_events
    assert _actions(client, "accion=pacientes") == ["pacientes.alta", "pacientes.ver"]
    assert _actions(client, "accion=pacientes.ver") == ["pacientes.ver"]
    # «pacientes» no atrapa una acción que solo empieza igual.
    assert _actions(client, "accion=pac") == []


def test_dates_are_inclusive_days_in_the_org_zone(admin_and_events: tuple[Client, User, User]) -> None:
    """23:30 del 1 de marzo en Ciudad de México ya es 2 de marzo en UTC: cuenta como día 1."""
    client, _, _ = admin_and_events
    assert _actions(client, "desde=2026-03-02&hasta=2026-03-02") == ["pacientes.alta"]
    assert _actions(client, "hasta=2026-03-01") == ["pacientes.ver"]
    assert _actions(client, "desde=2026-03-03&hasta=2026-03-03") == ["auth.login"]


def test_invalid_date_is_rejected(admin_and_events: tuple[Client, User, User]) -> None:
    client, _, _ = admin_and_events
    assert client.get("/api/bitacora?desde=ayer").status_code == 422


def test_filters_never_cross_organizations(
    admin_and_events: tuple[Client, User, User],
    make_org: Callable[..., Organization],
    make_member: Callable[..., User],
) -> None:
    client, _, _ = admin_and_events
    stranger_org = make_org()
    stranger = make_member(stranger_org)
    _at(datetime(2026, 3, 2, 12, 0, tzinfo=MX), "pacientes.ver", stranger_org, stranger)
    assert _actions(client, f"actor={stranger.pk}") == []
    assert _actions(client, "accion=pacientes") == ["pacientes.alta", "pacientes.ver"]
