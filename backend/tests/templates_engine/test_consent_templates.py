"""Plantillas de consentimiento (fase 9b): kind propio, esquema propio y base del país."""

from collections.abc import Callable
from typing import Any

import pytest
from django.test import Client

from apps.accounts.models import User
from apps.orgs.models import Organization
from apps.templates_engine.models import Template
from apps.templates_engine.validation import CONSENT, TemplateError, parse_template
from tests.conftest import post

pytestmark = pytest.mark.django_db

CONSENT_YAML = "clave: {clave}\nnombre: Mío\ntipo: tratamiento\ntexto: |\n  Yo, {{{{paciente}}}}, acepto.\n"


@pytest.fixture
def therapist(make_org: Callable[..., Organization], make_member: Callable[..., User]) -> Client:
    client = Client()
    client.force_login(make_member(make_org()))
    return client


def test_schema_checks_type_and_variables() -> None:
    assert parse_template(CONSENT_YAML.format(clave="a"), CONSENT)["tipo"] == "tratamiento"
    with pytest.raises(TemplateError) as bad_type:
        parse_template(CONSENT_YAML.format(clave="a").replace("tratamiento", "otro"), CONSENT)
    assert bad_type.value.errors[0].line == 3
    with pytest.raises(TemplateError) as bad_variable:
        parse_template(CONSENT_YAML.format(clave="a").replace("paciente", "pacinete"), CONSENT)
    assert "pacinete" in bad_variable.value.errors[0].message
    assert bad_variable.value.errors[0].line == 4


def test_country_pack_brings_its_base_consents() -> None:
    builtin = Template.objects.filter(organization__isnull=True, kind=Template.Kind.CONSENTIMIENTO)
    assert {t.key for t in builtin} >= {"tratamiento_mx", "aviso_privacidad_mx"}


def test_kind_param_separates_notes_and_consents(therapist: Client) -> None:
    url = "/api/plantillas?tipo=consentimiento"
    created = post(therapist, url, {"fuente": CONSENT_YAML.format(clave="mio")})
    assert created.status_code == 200, created.content
    assert created.json()["definicion"]["tipo"] == "tratamiento"
    # Un YAML de consentimiento no es una nota, ni al revés.
    assert post(therapist, "/api/plantillas", {"fuente": CONSENT_YAML.format(clave="x")}).status_code == 400
    consents: Any = {t["clave"] for t in therapist.get(url).json()}
    notes = {t["clave"] for t in therapist.get("/api/plantillas").json()}
    assert "mio" in consents and "tratamiento_mx" in consents and "soap" not in consents
    assert "mio" not in notes and "soap" in notes
    # Por id, solo con su tipo.
    template_id = created.json()["id"]
    assert therapist.get(f"/api/plantillas/{template_id}").status_code == 404
    assert therapist.get(f"/api/plantillas/{template_id}?tipo=consentimiento").status_code == 200
    again = post(
        therapist,
        f"/api/plantillas/{template_id}/versiones?tipo=consentimiento",
        {"fuente": CONSENT_YAML.format(clave="mio").replace("acepto", "sí acepto")},
    )
    assert again.json()["version"] == 2
