"""Paciente, capa A (administrativa): la cifra el servidor con su llave maestra para que
funcionen recordatorios y la API de citas. Nada identificante va en columnas en claro."""

import uuid
from typing import Any, ClassVar

from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.orgs.scope import OrgScopedManager, OrgScopedModel


class VisiblePatientManager(OrgScopedManager["Patient"]):
    """Pacientes de la organización activa, sin los bloqueados por una solicitud ARCO."""

    def get_queryset(self) -> models.QuerySet["Patient"]:
        return super().get_queryset().filter(blocked_at__isnull=True)


class Patient(OrgScopedModel):
    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    # Identificación y contacto en un solo sobre (contexto patient:<uid>).
    data_env: Any = models.BinaryField()
    created_at = models.DateTimeField(_("alta"), default=timezone.now)
    last_attended_at = models.DateTimeField(_("última atención"), null=True, blank=True)
    archived_at = models.DateTimeField(_("archivado"), null=True, blank=True)
    # Bloqueo por derechos ARCO: nadie lo ve; se conserva solo hasta que vence el plazo legal.
    blocked_at = models.DateTimeField(_("bloqueado"), null=True, blank=True)
    block_reason_env: Any = models.BinaryField(null=True)
    # Sintético, del recorrido guiado: se borra al terminarlo (no aplica la conservación legal).
    is_example = models.BooleanField(_("de ejemplo"), default=False)

    objects: ClassVar[VisiblePatientManager] = VisiblePatientManager()
    # Incluye bloqueados: solo para ver si un intento de acceso fue a uno bloqueado y para suprimir.
    with_blocked: ClassVar[OrgScopedManager[Any]] = OrgScopedManager()

    class Meta:
        verbose_name = _("paciente")
        verbose_name_plural = _("pacientes")

    def __str__(self) -> str:
        return f"paciente {self.pk}"
