"""Plantillas de notas, pruebas psicológicas y consentimientos (kind). No son datos clínicos: se
guardan en claro y las valida el servidor.

Una plantilla sin organización viene incluida con Monali (content/templates/, o del país:
apps/country_xx/content/consentimientos/). Cada cambio
crea una versión nueva y las viejas no se tocan nunca: una nota guarda la versión con la que
se escribió y se sigue viendo igual aunque la plantilla cambie.
"""

from typing import Any

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


class Template(models.Model):
    # No es OrgScopedModel: las incluidas no tienen organización. Filtrar siempre con visible_to().
    class Kind(models.TextChoices):
        NOTA = "nota", _("nota")
        PRUEBA = "prueba", _("prueba psicológica")
        CONSENTIMIENTO = "consentimiento", _("consentimiento")  # fase 9b: Markdown con variables

    kind = models.CharField(max_length=14, choices=Kind.choices, default=Kind.NOTA)
    organization = models.ForeignKey(
        "orgs.Organization", on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    key = models.CharField(max_length=40)
    archived_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = _("plantilla")
        verbose_name_plural = _("plantillas")
        constraints = [
            models.UniqueConstraint(fields=["organization", "key"], name="plantilla_clave_unica"),
            models.UniqueConstraint(
                fields=["key"], condition=Q(organization__isnull=True), name="plantilla_incluida_unica"
            ),
        ]

    def __str__(self) -> str:
        return self.key

    @classmethod
    def visible_to(cls, org_id: int, kind: str = Kind.NOTA) -> "models.QuerySet[Template]":
        # Por omisión solo notas: una nota nunca puede escribirse con una prueba ni al revés.
        return cls.objects.filter(Q(organization_id=org_id) | Q(organization__isnull=True), kind=kind)

    @property
    def builtin(self) -> bool:
        return self.organization_id is None


class TemplateVersion(models.Model):
    """Solo inserción (también por trigger en la base)."""

    template = models.ForeignKey(Template, on_delete=models.PROTECT, related_name="versions")
    version = models.PositiveIntegerField()
    source = models.TextField()  # el YAML tal cual
    definition = models.JSONField()  # el YAML ya validado
    sha256 = models.CharField(max_length=64)
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True, blank=True
    )
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["template", "version"], name="version_de_plantilla_unica")
        ]

    def __str__(self) -> str:
        return f"{self.template_id} v{self.version}"

    def save(self, *args: Any, **kwargs: Any) -> None:
        if self.pk is not None:
            raise ValueError("Las versiones de plantilla son de solo inserción.")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValueError("Las versiones de plantilla son de solo inserción.")
