"""ASVS B-03 (V7.4.2, V7.4.3, V7.4.5, V7.5.2): ver y cerrar las sesiones abiertas."""

from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from django.test import Client
from django.utils import timezone

from apps.accounts.sessions import STARTED
from apps.audit.models import AuditEvent
from apps.orgs.models import Membership, Organization, Role
from tests.conftest import PASSWORD, post

pytestmark = pytest.mark.django_db


def _session(user: Any, agent: str = "Firefox de prueba") -> Client:
    client = Client(HTTP_USER_AGENT=agent)
    assert post(client, "/api/auth/login", {"email": user.email, "password": PASSWORD}).status_code == 200
    return client


@pytest.fixture
def org(make_org: Callable[..., Organization]) -> Organization:
    return make_org(mode=Organization.Mode.MULTI)


def test_lists_only_my_sessions_and_marks_this_one(org: Organization, make_member: Any) -> None:
    me, someone = make_member(org), make_member(org)
    laptop, phone = _session(me, "Laptop"), _session(me, "Celular")
    _session(someone)
    listed = laptop.get("/api/auth/sesiones").json()
    assert sorted(s["navegador"] for s in listed) == ["Celular", "Laptop"]
    assert [s["navegador"] for s in listed if s["actual"]] == ["Laptop"]
    assert all(len(s["id"]) == 16 and s["inicio"] for s in listed)  # nunca la llave de sesión
    assert phone.get("/api/auth/sesiones").status_code == 200


def test_close_the_others_keeps_this_one(org: Organization, make_member: Any) -> None:
    me, someone = make_member(org), make_member(org)
    laptop, phone, tablet = _session(me), _session(me), _session(me)
    theirs = _session(someone)
    assert post(laptop, "/api/auth/sesiones/cerrar").json() == {"cerradas": 2}
    assert laptop.get("/api/auth/me").status_code == 200
    assert phone.get("/api/auth/me").status_code == 401
    assert tablet.get("/api/auth/me").status_code == 401
    assert theirs.get("/api/auth/me").status_code == 200
    assert AuditEvent.objects.get(action="auth.sesiones_cerradas").data == {"cerradas": 2}


def test_close_one_by_id_but_never_someone_elses(org: Organization, make_member: Any) -> None:
    me, someone = make_member(org), make_member(org)
    laptop, phone = _session(me, "Laptop"), _session(me, "Celular")
    theirs = _session(someone)
    phone_id = next(s["id"] for s in laptop.get("/api/auth/sesiones").json() if not s["actual"])
    their_id = theirs.get("/api/auth/sesiones").json()[0]["id"]
    assert post(laptop, "/api/auth/sesiones/cerrar", {"id": their_id}).status_code == 404
    assert theirs.get("/api/auth/me").status_code == 200
    assert post(laptop, "/api/auth/sesiones/cerrar", {"id": phone_id}).json() == {"cerradas": 1}
    assert phone.get("/api/auth/me").status_code == 401
    assert laptop.get("/api/auth/me").status_code == 200


def test_needs_a_session(db: None) -> None:
    assert Client().get("/api/auth/sesiones").status_code == 401
    assert post(Client(), "/api/auth/sesiones/cerrar").status_code == 401


def test_removing_a_member_closes_their_sessions(org: Organization, make_member: Any) -> None:
    admin = _session(make_member(org))
    leaving = make_member(org, Role.TERAPEUTA)
    theirs = _session(leaving)
    member = Membership.unscoped.get(user=leaving)
    assert admin.delete(f"/api/org/miembros/{member.pk}").status_code == 200
    assert theirs.get("/api/auth/me").status_code == 401


def test_admin_closes_a_members_sessions_without_removing_them(org: Organization, make_member: Any) -> None:
    """V7.4.5: p. ej. si una persona perdió su laptop con la sesión abierta."""
    admin = _session(make_member(org))
    therapist = make_member(org, Role.TERAPEUTA)
    laptop, phone = _session(therapist), _session(therapist)
    member = Membership.unscoped.get(user=therapist)
    url = f"/api/org/miembros/{member.pk}/cerrar-sesiones"
    assert post(laptop, url).status_code == 403  # solo quien administra miembros
    assert post(admin, url).json() == {"cerradas": 2}
    assert laptop.get("/api/auth/me").status_code == 401
    assert phone.get("/api/auth/me").status_code == 401
    assert admin.get("/api/auth/me").status_code == 200
    assert Membership.unscoped.filter(user=therapist).exists()  # sigue siendo miembro
    event = AuditEvent.objects.get(action="miembros.sesiones_cerradas")
    assert event.data == {"usuario": therapist.pk, "cerradas": 2}
    assert post(admin, "/api/org/miembros/999999/cerrar-sesiones").status_code == 404


def _started(client: Client, hours_ago: float) -> None:
    session = client.session
    session[STARTED] = (timezone.now() - timedelta(hours=hours_ago)).isoformat()
    session.save()


def test_a_session_has_a_maximum_life_even_with_activity(
    org: Organization, make_member: Any, settings: Any
) -> None:
    """ASVS B-05 (V7.3.2): renovarse en cada petición no la hace eterna."""
    settings.SESION_MAXIMA_HORAS = 12
    client = _session(make_member(org))
    _started(client, 11.9)
    assert client.get("/api/auth/me").status_code == 200
    _started(client, 12.1)
    assert client.get("/api/auth/me").status_code == 401
    assert AuditEvent.objects.filter(action="auth.logout").count() == 1


def test_an_older_session_without_start_gets_one(org: Organization, make_member: Any) -> None:
    client = _session(make_member(org))
    session = client.session
    del session[STARTED]
    session.save()
    assert client.get("/api/auth/me").status_code == 200
    assert STARTED in client.session
