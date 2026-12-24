"""Avisos automáticos (fase 10e): la cola entrega por el canal del contacto, sin guardar
el texto ni el destino en claro, y registra cada entrega en auditoría."""

from typing import Any

import pytest
from django.db import transaction

from apps.audit.models import AuditEvent
from apps.notifications import services
from apps.notifications.channels import ChannelError, Message, Sent
from apps.notifications.models import ChannelConfig, Delivery
from apps.notifications.tasks import enviar_aviso
from apps.orgs.models import Organization
from tests.conftest import database_contains

pytestmark = pytest.mark.django_db

EMAIL = "paciente-sintetico@ejemplo.mx"


class FakeChannel:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.sent: list[tuple[str, Message]] = []

    def send(self, to: str, message: Message) -> Sent:
        if self.fail:
            raise ChannelError("servicio caído")
        self.sent.append((to, message))
        return Sent()


def activar(org: Organization, *kinds: str) -> None:
    for kind in kinds:
        ChannelConfig.unscoped.create(organization=org, kind=kind, enabled=True, config_env=b"")


@pytest.fixture
def canal(monkeypatch: pytest.MonkeyPatch) -> FakeChannel:
    fake = FakeChannel()
    monkeypatch.setattr(services, "channel", lambda org, kind: fake)
    return fake


def test_notify_guarda_contacto_cifrado_y_encola_al_confirmar(
    org: Organization, django_capture_on_commit_callbacks: Any
) -> None:
    activar(org, "email")
    with django_capture_on_commit_callbacks(execute=False) as callbacks:
        services.notify(org, "aprobada", {"email": EMAIL}, ref="cita-1")
    assert len(callbacks) == 1
    delivery = Delivery.unscoped.get()
    assert delivery.estado == "pendiente"
    assert database_contains(EMAIL) == []


def test_si_la_operacion_se_revierte_no_se_envia_nada(
    org: Organization, django_capture_on_commit_callbacks: Any
) -> None:
    activar(org, "email")
    with (
        django_capture_on_commit_callbacks(execute=False) as callbacks,
        pytest.raises(RuntimeError),
        transaction.atomic(),
    ):
        services.notify(org, "aprobada", {"email": EMAIL}, ref="cita-1")
        raise RuntimeError("la aprobación falló")
    assert callbacks == []
    assert Delivery.unscoped.count() == 0


def test_entrega_por_el_canal_del_contacto_y_borra_el_destino(org: Organization, canal: FakeChannel) -> None:
    activar(org, "email")
    delivery = Delivery.unscoped.create(
        organization=org,
        evento="aprobada",
        estado="pendiente",
        to_env=services.seal_contacto(org, {"email": EMAIL}),
    )
    enviar_aviso.func(delivery.pk)
    delivery.refresh_from_db()
    assert delivery.estado == "enviado"
    assert delivery.canal == "email"
    assert delivery.sent_at is not None
    assert delivery.to_env is None
    assert canal.sent[0][0] == EMAIL
    assert database_contains(EMAIL) == []
    event = AuditEvent.objects.get(action="avisos.enviado")
    assert EMAIL not in str(event.data)


def test_sin_canal_activo_para_el_contacto_queda_registrado(org: Organization, canal: FakeChannel) -> None:
    activar(org, "email")
    delivery = Delivery.unscoped.create(
        organization=org,
        evento="aprobada",
        estado="pendiente",
        to_env=services.seal_contacto(org, {"telefono": "5512345678"}),
    )
    enviar_aviso.func(delivery.pk)
    delivery.refresh_from_db()
    assert delivery.estado == "sin_canal"
    assert delivery.to_env is None
    assert canal.sent == []


def test_fallo_del_canal_se_registra_sin_reintentar(
    org: Organization, monkeypatch: pytest.MonkeyPatch
) -> None:
    activar(org, "email")
    monkeypatch.setattr(services, "channel", lambda org, kind: FakeChannel(fail=True))
    delivery = Delivery.unscoped.create(
        organization=org,
        evento="aprobada",
        estado="pendiente",
        to_env=services.seal_contacto(org, {"email": EMAIL}),
    )
    enviar_aviso.func(delivery.pk)
    delivery.refresh_from_db()
    assert delivery.estado == "fallo"
    assert "servicio caído" in delivery.error
    assert delivery.to_env is None
    assert AuditEvent.objects.filter(action="avisos.fallo").count() == 1


def test_una_entrega_ya_enviada_no_se_repite(org: Organization, canal: FakeChannel) -> None:
    activar(org, "email")
    delivery = Delivery.unscoped.create(organization=org, evento="aprobada", estado="enviado", canal="email")
    enviar_aviso.func(delivery.pk)
    assert canal.sent == []


def test_notify_solo_guarda_los_datos_de_contacto(
    org: Organization, django_capture_on_commit_callbacks: Any
) -> None:
    activar(org, "email")
    with django_capture_on_commit_callbacks(execute=False):
        services.notify(org, "aprobada", {"email": EMAIL, "nombres": "Lucía", "apellidos": "Canario"})
    delivery = Delivery.unscoped.get()
    assert services.open_contacto(org, bytes(delivery.to_env)) == {"email": EMAIL}


def test_el_paciente_apaga_un_canal_y_el_aviso_sale_por_el_siguiente(
    org: Organization, canal: FakeChannel, django_capture_on_commit_callbacks: Any
) -> None:
    activar(org, "email", "whatsapp")
    contacto = {"email": EMAIL, "telefono": "5512345678", "avisos_off": ["email"]}
    with django_capture_on_commit_callbacks(execute=False):
        delivery = services.notify(org, "aprobada", contacto)
    enviar_aviso.func(delivery.pk)
    assert Delivery.unscoped.get().canal == "whatsapp"
    assert canal.sent[0][0] == "5512345678"


def test_con_todos_sus_canales_apagados_no_se_envia(
    org: Organization, canal: FakeChannel, django_capture_on_commit_callbacks: Any
) -> None:
    activar(org, "email", "whatsapp")
    contacto = {"email": EMAIL, "telefono": "5512345678", "avisos_off": ["email", "whatsapp"]}
    with django_capture_on_commit_callbacks(execute=False):
        delivery = services.notify(org, "aprobada", contacto)
    enviar_aviso.func(delivery.pk)
    assert Delivery.unscoped.get().estado == "sin_canal"
    assert canal.sent == []
