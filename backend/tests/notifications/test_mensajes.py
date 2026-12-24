"""Mensajes personalizados de los avisos: el consultorio cambia asunto y cuerpo de
cada evento con variables; vacío vuelve al texto por defecto."""

from collections.abc import Callable
from typing import Any

import pytest
from django.test import Client

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.crypto.master import encrypt_server
from apps.notifications import services
from apps.notifications.models import Delivery, MessageTemplate
from apps.notifications.templates import EVENTOS, render, variables_invalidas
from apps.orgs.models import Organization, Role
from tests.conftest import post
from tests.notifications.test_avisos import EMAIL, FakeChannel, activar

pytestmark = pytest.mark.django_db

DATOS = {
    "fecha": "2 de noviembre de 2026",
    "hora": "10:00",
    "terapeuta": "Dra. Sintética",
    "direccion": "Calle Falsa 123",
    "sala": "Sala 1",
    "paciente": "Lucía",
}


def plantilla(org: Organization, evento: str = "aprobada", asunto: str = "", cuerpo: str = "") -> None:
    MessageTemplate.unscoped.create(organization=org, evento=evento, asunto=asunto, cuerpo=cuerpo)


def test_la_plantilla_sustituye_todas_las_variables(org: Organization) -> None:
    plantilla(
        org,
        asunto="Cita en {consultorio}",
        cuerpo="Hola {paciente}: {fecha} a las {hora} con {terapeuta}, {sala}, {direccion}.",
    )
    message = render(org, "aprobada", DATOS)
    assert message.subject == f"Cita en {org.name}"
    assert message.text == (
        "Hola Lucía: 2 de noviembre de 2026 a las 10:00 con Dra. Sintética, Sala 1, Calle Falsa 123."
    )


def test_campo_vacio_usa_el_texto_por_defecto(org: Organization) -> None:
    default = render(org, "aprobada", {})
    plantilla(org, cuerpo="Hola {paciente}")
    message = render(org, "aprobada", {})
    assert message.subject == default.subject
    assert message.text == "Hola "  # la variable sin dato queda vacía


def test_sin_plantilla_cada_evento_tiene_asunto_y_texto(org: Organization) -> None:
    for evento in EVENTOS:
        message = render(org, evento, {})
        assert message.subject and message.text and org.name in message.text, evento


def test_solo_se_aceptan_variables_conocidas() -> None:
    assert variables_invalidas("Hola {paciente} a las {hora}") == []
    assert variables_invalidas("{x.__class__} {apellidos} {}") == ["{x.__class__}", "{apellidos}", "{}"]


def test_la_plantilla_es_de_su_organizacion(org: Organization, make_org: Callable[..., Organization]) -> None:
    plantilla(make_org(), cuerpo="De otra org")
    assert render(org, "aprobada", {}).text != "De otra org"


def test_la_entrega_usa_la_plantilla_y_los_datos_sellados(
    org: Organization, monkeypatch: pytest.MonkeyPatch, django_capture_on_commit_callbacks: Any
) -> None:
    activar(org, "email")
    canal = FakeChannel()
    monkeypatch.setattr(services, "channel", lambda org, kind: canal)
    plantilla(org, cuerpo="Hola {paciente}, {hora}")
    with django_capture_on_commit_callbacks(execute=False):
        delivery = services.notify(
            org,
            "aprobada",
            {"email": EMAIL, "nombres": "Lucía María", "apellidos": "Canario"},
            datos={"hora": "10:00"},
        )
    services.entregar(delivery.pk)
    assert canal.sent[0][1].text == "Hola Lucía, 10:00"  # solo el primer nombre
    assert Delivery.unscoped.get().to_env is None


def test_notify_sella_los_datos_sin_apellidos(
    org: Organization, django_capture_on_commit_callbacks: Any
) -> None:
    activar(org, "email")
    with django_capture_on_commit_callbacks(execute=False):
        services.notify(org, "aprobada", {"email": EMAIL, "nombres": "Lucía", "apellidos": "Canario"})
    sealed = bytes(Delivery.unscoped.get().to_env)
    assert services.open_contacto(org, sealed) == {"email": EMAIL}
    assert services.open_datos(org, sealed) == {"paciente": "Lucía"}
    assert b"Canario" not in sealed and b"Luc" not in sealed


def test_una_entrega_pendiente_del_formato_anterior_sigue_saliendo(
    org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Las entregas encoladas antes de actualizar guardan el contacto plano, sin datos."""
    activar(org, "email")
    canal = FakeChannel()
    monkeypatch.setattr(services, "channel", lambda org, kind: canal)
    old = encrypt_server(f'{{"email": "{EMAIL}"}}'.encode(), f"avisos:{org.pk}:entrega")
    delivery = Delivery.unscoped.create(organization=org, evento="aprobada", estado="pendiente", to_env=old)
    services.entregar(delivery.pk)
    assert canal.sent[0][0] == EMAIL


# --- API ---


def test_lista_cada_evento_con_su_texto_por_defecto(admin: Client, org: Organization) -> None:
    rows = admin.get("/api/avisos/mensajes").json()
    assert [r["evento"] for r in rows] == list(EVENTOS)
    aprobada = rows[EVENTOS.index("aprobada")]
    assert aprobada["asunto"] == "" and aprobada["cuerpo"] == ""
    assert aprobada["asunto_defecto"] == render(org, "aprobada", {}).subject


def test_guardar_y_restaurar_un_mensaje(admin: Client, org: Organization) -> None:
    res = post(
        admin, "/api/avisos/mensajes/aprobada", {"asunto": "Listo", "cuerpo": "Hola {paciente}"}, method="put"
    )
    assert res.status_code == 200
    assert res.json()["cuerpo"] == "Hola {paciente}"
    assert render(org, "aprobada", {"paciente": "Ana"}).text == "Hola Ana"
    event = AuditEvent.objects.get(action="avisos.mensaje")
    assert event.data == {"evento": "aprobada"}  # sin el texto

    post(admin, "/api/avisos/mensajes/aprobada", {"asunto": "", "cuerpo": ""}, method="put")
    assert MessageTemplate.unscoped.count() == 0


def test_rechaza_variables_desconocidas_y_eventos_raros(admin: Client) -> None:
    res = post(admin, "/api/avisos/mensajes/aprobada", {"cuerpo": "Hola {x.__class__}"}, method="put")
    assert res.status_code == 422 and "{x.__class__}" in res.json()["detail"]
    assert post(admin, "/api/avisos/mensajes/otro", {"cuerpo": "Hola"}, method="put").status_code == 404
    assert MessageTemplate.unscoped.count() == 0


def test_rechaza_textos_demasiado_largos(admin: Client) -> None:
    res = post(admin, "/api/avisos/mensajes/aprobada", {"cuerpo": "x" * 1001}, method="put")
    assert res.status_code == 422


@pytest.mark.parametrize("role", [Role.TERAPEUTA, Role.RECEPCIONISTA])
def test_los_mensajes_son_solo_para_admins(
    role: str, org: Organization, make_member: Callable[..., User], login_as: Callable[[User], Client]
) -> None:
    client = login_as(make_member(org, role))
    assert client.get("/api/avisos/mensajes").status_code == 403
    assert post(client, "/api/avisos/mensajes/aprobada", {"cuerpo": "x"}, method="put").status_code == 403
