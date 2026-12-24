from collections.abc import Callable

import pytest
from django.test import Client

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.notifications import services
from apps.notifications.models import Delivery
from apps.orgs.models import Organization, Role
from tests.conftest import database_contains, post
from tests.notifications.conftest import TOKEN, FakeAPI, http_error

pytestmark = pytest.mark.django_db

EMAIL = "paciente-sintetico@ejemplo.mx"


def test_lists_every_channel_and_its_fields(admin: Client) -> None:
    channels = {c["canal"]: c for c in admin.get("/api/avisos").json()}
    assert set(channels) == {"email", "telegram", "whatsapp", "wame"}
    assert channels["telegram"] == {
        "canal": "telegram",
        "activo": False,
        "campos": [{"nombre": "token", "secreto": True}],
        "valores": {},
        "guardados": [],
    }


def test_secrets_are_encrypted_and_never_returned(admin: Client, org: Organization) -> None:
    res = post(admin, "/api/avisos/telegram", {"activo": True, "valores": {"token": TOKEN}}, method="put")
    assert res.status_code == 200
    [telegram] = [c for c in admin.get("/api/avisos").json() if c["canal"] == "telegram"]
    assert telegram["activo"] is True and telegram["guardados"] == ["token"]
    assert TOKEN not in admin.get("/api/avisos").content.decode()
    assert database_contains(TOKEN) == []  # ni en la tabla ni en la bitácora
    event = AuditEvent.objects.get(action="avisos.configurar")
    assert event.data == {"canal": "telegram", "activo": True}

    # Guardar sin volver a escribir el secreto lo conserva.
    post(admin, "/api/avisos/telegram", {"activo": False, "valores": {"token": ""}}, method="put")
    assert services.config(org, "telegram")["token"] == TOKEN


def test_invalid_settings_are_rejected(admin: Client) -> None:
    res = post(
        admin, "/api/avisos/telegram", {"activo": True, "valores": {"token": "no-es-token"}}, method="put"
    )
    assert res.status_code == 422
    assert post(admin, "/api/avisos/fax", {"activo": True}, method="put").status_code == 404


@pytest.mark.parametrize("role", [Role.TERAPEUTA, Role.RECEPCIONISTA, Role.SUPERVISOR, Role.AUDITOR])
def test_only_admins_configure_channels(
    role: str, org: Organization, make_member: Callable[..., User], login_as: Callable[[User], Client]
) -> None:
    client = login_as(make_member(org, role))
    assert client.get("/api/avisos").status_code == 403
    assert post(client, "/api/avisos/wame", {"activo": True}, method="put").status_code == 403
    assert post(client, "/api/avisos/wame/prueba", {"destino": "5512345678"}).status_code == 403


def test_test_message(admin: Client, api: FakeAPI) -> None:
    assert post(admin, "/api/avisos/wame/prueba", {"destino": "5512345678"}).status_code == 422  # inactivo
    post(admin, "/api/avisos/wame", {"activo": True}, method="put")
    res = post(admin, "/api/avisos/wame/prueba", {"destino": "5512345678"})
    assert res.status_code == 200 and res.json()["link"].startswith("https://wa.me/525512345678?text=")

    post(admin, "/api/avisos/telegram", {"activo": True, "valores": {"token": TOKEN}}, method="put")
    api.replies = {"/getMe": {"ok": True, "result": {"username": "consultorio_bot"}}}
    assert post(admin, "/api/avisos/telegram/prueba", {}).json() == {"link": "", "bot": "consultorio_bot"}
    api.replies = {"/getMe": http_error(401, {"ok": False, "description": "Unauthorized"})}
    res = post(admin, "/api/avisos/telegram/prueba", {})
    assert res.status_code == 422 and "Unauthorized" in res.json()["detail"]

    results = list(AuditEvent.objects.filter(action="avisos.prueba").values_list("data", flat=True))
    assert results == [
        {"canal": "wame", "ok": False},
        {"canal": "wame", "ok": True},
        {"canal": "telegram", "ok": True},
        {"canal": "telegram", "ok": False},
    ]


def test_registro_de_entregas_no_muestra_texto_ni_destino(admin: Client, org: Organization) -> None:
    Delivery.unscoped.create(organization=org, evento="aprobada", estado="enviado", canal="email")
    Delivery.unscoped.create(
        organization=org,
        evento="tarea_asignada",
        estado="pendiente",
        to_env=services.seal_contacto(org, {"email": EMAIL}),
    )
    rows = admin.get("/api/avisos/entregas").json()
    assert [r["evento"] for r in rows] == ["tarea_asignada", "aprobada"]  # el más reciente primero
    assert rows[1]["estado"] == "enviado" and rows[1]["canal"] == "email"
    assert EMAIL not in admin.get("/api/avisos/entregas").content.decode()


@pytest.mark.parametrize("role", [Role.TERAPEUTA, Role.RECEPCIONISTA])
def test_el_registro_de_entregas_es_solo_para_admins(
    role: str, org: Organization, make_member: Callable[..., User], login_as: Callable[[User], Client]
) -> None:
    assert login_as(make_member(org, role)).get("/api/avisos/entregas").status_code == 403


def test_canales_activos_para_la_ficha_del_paciente(
    org: Organization, make_member: Callable[..., User], login_as: Callable[[User], Client]
) -> None:
    from tests.notifications.test_avisos import activar

    activar(org, "email", "wame")
    recepcion = login_as(make_member(org, Role.RECEPCIONISTA))
    assert sorted(recepcion.get("/api/avisos/activos").json()) == ["email", "wame"]
    assert login_as(make_member(org, Role.AUDITOR)).get("/api/avisos/activos").status_code == 403
