import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.orgs.scope import OrgScopedModel


class BackupKey(models.Model):
    """Llave pública de los respaldos (apps.crypto.backup.new_key). La vigente es la última.

    No guarda la frase ni la llave privada: con esto solo se cifra."""

    key = models.BinaryField(_("llave"))
    created_at = models.DateTimeField(_("fecha"), auto_now_add=True)

    class Meta:
        verbose_name = _("llave de respaldos")
        verbose_name_plural = _("llaves de respaldos")
        ordering = ["id"]

    def __str__(self) -> str:
        return f"{self.pk} {self.created_at:%Y-%m-%d}"


class Export(OrgScopedModel):
    """Una exportación (fase 12a). Abre, por un rato, los endpoints que entregan los datos.

    En 12a se aprueba al crearse; el flujo de dos personas (12b) solo llena `approved_*` después."""

    class Kind(models.TextChoices):
        ABIERTA = "abierta", _("copia abierta")
        PAQUETE = "paquete", _("paquete Monali")

    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    kind = models.CharField(_("tipo"), max_length=8, choices=Kind.choices)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField()

    class Meta:
        verbose_name = _("exportación")
        verbose_name_plural = _("exportaciones")


class Import(OrgScopedModel):
    """Una importación de paquete Monali en curso o terminada (fase 12c).

    `maps` guarda, de una llamada a otra, los ids del paquete y los de esta instancia."""

    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now)
    finished_at = models.DateTimeField(null=True, blank=True)
    counts = models.JSONField(default=dict)  # los del manifiesto: se comparan al terminar
    maps = models.JSONField(default=dict)

    class Meta:
        verbose_name = _("importación")
        verbose_name_plural = _("importaciones")
