"""Fase 10b: CORS por organización, sin CSRF en la API pública, y reto ALTCHA opcional."""

import base64
import json
from collections.abc import Callable
from typing import Any

import pytest
from altcha.v1 import solve_challenge
from django.core.cache import caches
from django.core.cache.backends.db import DatabaseCache
from django.test import Client

from apps.accounts.models import User
from tests.conftest import post
from tests.scheduling.conftest import CONTACT, Agenda, future_monday

pytestmark = pytest.mark.django_db

BASE = "/api/public/v1/consultorio-prueba"
FRIEND, STRANGER = "https://amigo.example.com", "https://extrano.example.com"


@pytest.fixture
def friendly(open_agenda: Agenda) -> Agenda:
    open_agenda.org.booking_origins = [FRIEND]
    open_agenda.org.save()
    return open_agenda


def _body(a: Agenda, **extra: Any) -> dict[str, Any]:
    return {
        "terapeuta": a.therapists[0].pk,
        "tipo": a.type.pk,
        "inicio": future_monday().isoformat(),
        **CONTACT,
        **extra,
    }


def test_an_authorized_origin_gets_cors_headers(friendly: Agenda) -> None:
    ok = Client().get(BASE, HTTP_ORIGIN=FRIEND)
    assert ok["Access-Control-Allow-Origin"] == FRIEND and "Origin" in ok["Vary"]
    assert "Access-Control-Allow-Credentials" not in ok  # sin cookies
    other = Client().get(BASE, HTTP_ORIGIN=STRANGER)
    assert other.status_code == 200 and "Access-Control-Allow-Origin" not in other


def test_preflight_only_for_authorized_origins(friendly: Agenda) -> None:
    ask: dict[str, Any] = {
        "HTTP_ACCESS_CONTROL_REQUEST_METHOD": "POST",
        "HTTP_ACCESS_CONTROL_REQUEST_HEADERS": "content-type",
    }
    ok = Client().options(f"{BASE}/solicitudes", HTTP_ORIGIN=FRIEND, **ask)
    assert ok.status_code == 204 and ok["Access-Control-Allow-Origin"] == FRIEND
    assert "POST" in ok["Access-Control-Allow-Methods"]
    assert "content-type" in ok["Access-Control-Allow-Headers"].lower()
    denied = Client().options(f"{BASE}/solicitudes", HTTP_ORIGIN=STRANGER, **ask)
    assert denied.status_code == 403 and "Access-Control-Allow-Origin" not in denied
    unknown = Client().options("/api/public/v1/no-existe/solicitudes", HTTP_ORIGIN=FRIEND, **ask)
    assert unknown.status_code == 403


def test_the_public_api_needs_no_csrf_token(friendly: Agenda) -> None:
    """Desde otro dominio no hay cookie CSRF; tampoco sesión que robar."""
    strict = Client(enforce_csrf_checks=True)
    response = post(strict, f"{BASE}/solicitudes", _body(friendly))
    assert response.status_code == 201


def test_the_admin_sets_normalized_origins(friendly: Agenda, login_as: Callable[[User], Client]) -> None:
    admin = login_as(friendly.admin)
    bad = post(admin, "/api/org", {"dominios": ["ftp://x.mx"]}, method="patch")
    assert (bad.status_code, bad.json()["code"]) == (400, "dominios")
    assert post(admin, "/api/org", {"dominios": ["https://x.mx/pagina"]}, method="patch").status_code == 400
    # Van tal cual a la CSP de /r/<dirección> (fase 10c): nada de usuario, espacios ni «;».
    for sneaky in ["https://a; script-src *@x.mx", "https://user:pw@x.mx", "https://x.mx:99999"]:
        assert post(admin, "/api/org", {"dominios": [sneaky]}, method="patch").status_code == 400
    ok = post(admin, "/api/org", {"dominios": ["https://Amigo.MX/", "http://localhost:8080"]}, method="patch")
    assert ok.json()["dominios"] == ["http://localhost:8080", "https://amigo.mx"]


# --- ALTCHA ---


def _solve(challenge: dict[str, Any]) -> str:
    """Lo que hace el navegador: busca el número y arma el payload en base64."""
    found = challenge["challenge"]
    solution = solve_challenge(found, challenge["salt"], max_number=challenge["maxNumber"])
    assert solution is not None
    payload = {
        "algorithm": challenge["algorithm"],
        "challenge": challenge["challenge"],
        "number": solution.number,
        "salt": challenge["salt"],
        "signature": challenge["signature"],
    }
    return base64.b64encode(json.dumps(payload).encode()).decode()


def test_used_solutions_live_in_a_cache_shared_by_every_worker() -> None:
    """En la caché de cada proceso, la misma solución pasaría una vez por worker de gunicorn."""
    assert isinstance(caches["default"], DatabaseCache)


def test_altcha_is_off_by_default(open_agenda: Agenda) -> None:
    assert Client().get(BASE).json()["altcha"] is False
    assert post(Client(), f"{BASE}/solicitudes", _body(open_agenda)).status_code == 201


def test_altcha_when_on_requires_a_fresh_solution(open_agenda: Agenda) -> None:
    open_agenda.org.booking_altcha = True
    open_agenda.org.save()
    assert Client().get(BASE).json()["altcha"] is True
    missing = post(Client(), f"{BASE}/solicitudes", _body(open_agenda))
    assert (missing.status_code, missing.json()["code"]) == (400, "altcha")
    forged = post(Client(), f"{BASE}/solicitudes", _body(open_agenda, altcha="bm8="))
    assert (forged.status_code, forged.json()["code"]) == (400, "altcha")
    proof = _solve(Client().get(f"{BASE}/reto").json())
    assert post(Client(), f"{BASE}/solicitudes", _body(open_agenda, altcha=proof)).status_code == 201
    later = (future_monday().replace(hour=12)).isoformat()
    replay = post(Client(), f"{BASE}/solicitudes", _body(open_agenda, altcha=proof, inicio=later))
    assert (replay.status_code, replay.json()["code"]) == (400, "altcha")
