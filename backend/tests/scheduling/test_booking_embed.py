"""Fase 10c: /r/<dirección> se deja incrustar solo en los dominios de la organización."""

from pathlib import Path
from typing import Any

import pytest
from django.test import Client, override_settings

from tests.scheduling.conftest import Agenda

pytestmark = pytest.mark.django_db

FRIEND, OTHER = "https://amigo.example.com", "http://localhost:8080"


@pytest.fixture
def dist(tmp_path: Path) -> Path:
    (tmp_path / "index.html").write_text("<!doctype html><title>Monali</title>")
    return tmp_path


def _get(dist: Path, path: str) -> Any:
    with override_settings(WHITENOISE_ROOT=str(dist)):
        response = Client().get(path)
    assert response.status_code == 200
    return response


def _ancestors(response: Any) -> str:
    rules: dict[str, str] = dict(
        r.strip().split(" ", 1) for r in response["Content-Security-Policy"].split(";")
    )
    return rules["frame-ancestors"]


@pytest.mark.parametrize("path", ["/r/consultorio-prueba", "/r/consultorio-prueba/cita"])
def test_authorized_domains_may_embed_the_booking_page(open_agenda: Agenda, dist: Path, path: str) -> None:
    open_agenda.org.booking_origins = [FRIEND, OTHER]
    open_agenda.org.save()
    response = _get(dist, path)
    assert _ancestors(response) == f"{FRIEND} {OTHER}"
    assert "X-Frame-Options" not in response
    assert "script-src 'self'" in response["Content-Security-Policy"]  # el resto de la CSP sigue


@pytest.mark.parametrize("path", ["/r/consultorio-prueba", "/r/no-existe"])
def test_without_domains_nobody_embeds_it(open_agenda: Agenda, dist: Path, path: str) -> None:
    assert _ancestors(_get(dist, path)) == "'none'"


def test_the_rest_of_the_app_is_never_embedded(open_agenda: Agenda, dist: Path) -> None:
    open_agenda.org.booking_origins = [FRIEND]
    open_agenda.org.save()
    response = _get(dist, "/agenda")
    assert _ancestors(response) == "'none'"
    assert response["X-Frame-Options"] == "DENY"
