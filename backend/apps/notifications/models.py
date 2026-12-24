from typing import Any

from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.orgs.scope import OrgScopedModel


class ChannelConfig(OrgScopedModel):
    """Credenciales de un canal de aviso. Todo el JSON va cifrado con la llave del servidor
    (contexto avisos:<org>:<canal>): el servidor las necesita para enviar."""

    kind = models.CharField(max_length=20)
    enabled = models.BooleanField(default=False)
    config_env: Any = models.BinaryField()
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("canal de aviso")
        verbose_name_plural = _("canales de aviso")
        constraints = (models.UniqueConstraint(fields=("organization", "kind"), name="canal_unico_por_org"),)

    def __str__(self) -> str:
        return self.kind


class TelegramInvite(OrgScopedModel):
    """Deep link t.me/<bot>?start=<token> para que el paciente se suscriba. Solo se guarda el hash."""

    patient = models.ForeignKey("patients.Patient", on_delete=models.CASCADE, related_name="+")
    token_hash = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = _("invitación de Telegram")
        verbose_name_plural = _("invitaciones de Telegram")

    def __str__(self) -> str:
        return f"invitación {self.pk}"


class Delivery(OrgScopedModel):
    """Registro de un aviso automático. Nunca guarda el texto. El destino va cifrado solo
    mientras el aviso está pendiente; al terminar se borra (to_env = NULL)."""

    evento = models.CharField(max_length=40)
    estado = models.CharField(max_length=12, default="pendiente")  # pendiente|enviado|fallo|sin_canal
    canal = models.CharField(max_length=20, blank=True, default="")
    referencia = models.CharField(max_length=64, blank=True, default="")
    error = models.CharField(max_length=120, blank=True, default="")
    to_env: Any = models.BinaryField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = _("entrega de aviso")
        verbose_name_plural = _("entregas de aviso")

    def __str__(self) -> str:
        return f"{self.evento} {self.estado}"


class MessageTemplate(OrgScopedModel):
    """Texto propio de un aviso automático. No es clínico: lo escribe el consultorio,
    igual para todos los pacientes, y las variables se llenan al enviar."""

    evento = models.CharField(max_length=40)
    asunto = models.CharField(max_length=200, blank=True, default="")
    cuerpo = models.CharField(max_length=1000, blank=True, default="")  # cabe en Telegram y WhatsApp
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("mensaje de aviso")
        verbose_name_plural = _("mensajes de aviso")
        constraints = (
            models.UniqueConstraint(fields=("organization", "evento"), name="mensaje_unico_por_org"),
        )

    def __str__(self) -> str:
        return self.evento
