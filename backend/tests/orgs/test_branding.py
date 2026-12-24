"""Fase 12e: color de marca con contraste AA y logo de la organización."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.orgs.branding import contrast, meets_aa
from apps.orgs.models import Organization, Role
from tests.conftest import post

VECTORS: list[dict[str, Any]] = json.loads(
    (Path(__file__).resolve().parents[3] / "spec" / "contrast-vectors.json").read_text()
)
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


@pytest.mark.parametrize("v", VECTORS, ids=lambda v: f"{v['color']}-{v['fondo']}")
def test_contrast_vectors(v: dict[str, Any]) -> None:
    assert round(contrast(v["color"], v["fondo"]), 2) == v["razon"]
    if v["fondo"] == "#e4dcf3":
        assert meets_aa(v["color"]) is v["aa"]


@pytest.fixture
def org(make_org: Callable[..., Organization]) -> Organization:
    return make_org(mode=Organization.Mode.MULTI)


@pytest.fixture
def admin(org: Organization, make_member: Callable[..., User], login_as: Callable[[User], Client]) -> Client:
    return login_as(make_member(org))


def test_color_needs_aa_contrast(org: Organization, admin: Client) -> None:
    low = post(admin, "/api/org", {"color": "#4caf50"}, "patch")
    assert (low.status_code, low.json()["code"]) == (400, "color")
    assert post(admin, "/api/org", {"color": "#1F5FA8"}, "patch").json()["color"] == "#1f5fa8"
    assert post(admin, "/api/org", {"color": "verde"}, "patch").status_code in (400, 422)
    assert post(admin, "/api/org", {"color": ""}, "patch").json()["color"] == ""  # vuelve al morado
    me = admin.get("/api/auth/me").json()["organizacion"]
    assert (me["color"], me["logo"]) == ("", False)


def _logo(name: str, content: bytes) -> dict[str, Any]:
    return {"archivo": SimpleUploadedFile(name, content)}


def test_logo_upload_serve_and_delete(org: Organization, admin: Client) -> None:
    assert admin.post("/api/org/logo", _logo("a.svg", b"<svg onload=alert(1)>")).status_code == 400
    assert admin.post("/api/org/logo", _logo("a.jpg", PNG)).status_code == 400  # extensión no coincide
    assert admin.post("/api/org/logo", _logo("a.png", PNG + b"0" * 256 * 1024)).status_code == 413
    assert admin.post("/api/org/logo", _logo("a.png", PNG)).json()["logo"] is True
    served = admin.get("/api/org/logo")
    assert (served["Content-Type"], served["X-Content-Type-Options"], served.content) == (
        "image/png",
        "nosniff",
        PNG,
    )
    assert admin.get("/api/auth/me").json()["organizacion"]["logo"] is True
    assert admin.delete("/api/org/logo").json()["logo"] is False
    assert admin.get("/api/org/logo").status_code == 404
    assert AuditEvent.objects.filter(action="org.logo", organization_id=org.pk).count() == 2


def test_only_org_editors_change_branding(
    org: Organization, make_member: Callable[..., User], login_as: Callable[[User], Client]
) -> None:
    therapist = login_as(make_member(org, Role.TERAPEUTA))
    assert post(therapist, "/api/org", {"color": "#1f5fa8"}, "patch").status_code == 403
    assert therapist.post("/api/org/logo", _logo("a.png", PNG)).status_code == 403
    assert therapist.delete("/api/org/logo").status_code == 403
