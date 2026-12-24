"""Fase 10b: Schemathesis contra el OpenAPI de la API pública.

Genera peticiones (válidas e inválidas) para cada operación de /api/public/v1/openapi.json y
exige dos cosas: ningún 500 y ningún dato de la capa clínica ni de contacto en una respuesta.
`make fuzz-public` corre miles de ejemplos (MONALI_FUZZ_EJEMPLOS); `make test`, unos cuantos.
"""

import json
import os
from collections.abc import Callable, Iterator
from typing import Any

import hypothesis
import pytest
import schemathesis
from django.core.cache import cache
from django.core.signals import request_finished, request_started
from django.db import close_old_connections
from schemathesis.checks import not_a_server_error

from apps.accounts.models import User
from apps.orgs.models import Organization
from apps.scheduling.models import BookingRequest
from apps.scheduling.services import approve, request_booking
from config.api import public_api
from config.wsgi import application
from tests.scheduling.conftest import CONTACT, future_monday, make_agenda

# El mismo openapi.json que sirve /api/public/v1/openapi.json, sin pasar por la red.
schema = schemathesis.openapi.from_dict(public_api.get_openapi_schema())
schema.app = application

SLUG, CODE = "consultorio-prueba", "123456"
CANARY = "Zorrocanario"  # nombre del paciente: si sale en una respuesta, hay fuga
# Claves que la API pública nunca devuelve: contacto, expediente, notas.
FORBIDDEN_KEYS = {"email", "telefono", "nombres", "apellidos", "curp", "paciente", "nota", "contacto"}
SECRETS = {CANARY, *CONTACT.values()}


def _keys(data: Any) -> Iterator[str]:
    if isinstance(data, dict):
        for key, value in data.items():
            yield key
            yield from _keys(value)
    elif isinstance(data, list):
        for item in data:
            yield from _keys(item)


@schemathesis.check
def no_clinical_data(ctx: Any, response: Any, case: Any) -> bool:
    text = response.text
    leaked = [s for s in SECRETS if s in text]
    assert not leaked, f"dato privado en la respuesta: {leaked}"
    try:
        body = json.loads(text)
    except ValueError:
        return True
    keys = FORBIDDEN_KEYS.intersection(_keys(body))
    assert not keys, f"campo privado en la respuesta: {keys}"
    return True


@pytest.fixture
def seeded(make_org: Callable[..., Organization], make_member: Callable[..., User]) -> str:
    """Una agenda abierta con una solicitud pendiente y una aprobada (folios conocidos)."""
    agenda = make_agenda(make_org(mode=Organization.Mode.MULTI, booking_slug=SLUG), make_member)
    agenda.type.online_booking = True
    agenda.type.save()
    agenda.patient = agenda.make_patient(CANARY)
    therapist = agenda.therapists[0]
    request_booking(agenda.org, therapist, agenda.type, future_monday(), CONTACT, code=CODE)
    later = request_booking(
        agenda.org, therapist, agenda.type, future_monday().replace(hour=12), CONTACT, code=CODE
    )
    approve(later, patient=agenda.patient, room=agenda.rooms[0], by=agenda.admin)
    return str(BookingRequest.unscoped.order_by("pk").values_list("folio", flat=True).first())


@pytest.fixture
def keep_connection() -> Iterator[None]:
    """Como el Client de Django: que el fin de cada petición no cierre la base de la prueba."""
    request_started.disconnect(close_old_connections)
    request_finished.disconnect(close_old_connections)
    yield
    request_started.connect(close_old_connections)
    request_finished.connect(close_old_connections)


@pytest.mark.django_db
@pytest.mark.usefixtures("keep_connection")
@schema.parametrize()
@hypothesis.settings(
    max_examples=int(os.environ.get("MONALI_FUZZ_EJEMPLOS", "25")),
    deadline=None,
    suppress_health_check=list(hypothesis.HealthCheck),
)
def test_public_api_never_fails_nor_leaks(case: Any, seeded: str, settings: Any) -> None:
    settings.ALLOWED_HOSTS = ["localhost"]  # el cliente WSGI de Schemathesis
    cache.clear()  # el límite por IP tiene su propia prueba; aquí estorbaría
    if "slug" in (case.path_parameters or {}):
        case.path_parameters["slug"] = SLUG
    if "folio" in (case.path_parameters or {}):
        case.path_parameters["folio"] = seeded
        if isinstance(case.body, dict):
            case.body["codigo"] = CODE
    case.call_and_validate(checks=[not_a_server_error, no_clinical_data])
