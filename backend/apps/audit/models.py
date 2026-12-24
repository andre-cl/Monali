from typing import Any

from django.db import models
from django.utils.translation import gettext_lazy as _


class AuditEvent(models.Model):
    """Una fila de la bitácora. Solo inserción: la base de datos bloquea UPDATE y DELETE."""

    created_at = models.DateTimeField(_("fecha"))
    # Enteros y no llaves foráneas: la bitácora no debe impedir ni seguir cambios en otras tablas.
    actor_id = models.BigIntegerField(_("usuario"), null=True)
    organization_id = models.BigIntegerField(_("organización"), null=True, db_index=True)
    action = models.CharField(_("acción"), max_length=100)
    object_type = models.CharField(_("tipo de objeto"), max_length=100, blank=True)
    object_id = models.CharField(_("id del objeto"), max_length=64, blank=True)
    ip = models.GenericIPAddressField(_("IP"), null=True)
    data = models.JSONField(_("datos"), default=dict)
    prev_hash = models.CharField(_("hash anterior"), max_length=64)
    hash = models.CharField(_("hash"), max_length=64, unique=True)

    class Meta:
        verbose_name = _("evento de bitácora")
        verbose_name_plural = _("bitácora")
        ordering = ["id"]

    def __str__(self) -> str:
        return f"{self.pk} {self.action}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if self.pk is not None:
            raise ValueError("La bitácora es de solo inserción.")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValueError("La bitácora es de solo inserción.")
