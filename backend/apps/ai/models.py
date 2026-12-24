from typing import Any

from django.db import models
from django.utils.translation import gettext_lazy as _

from apps.orgs.scope import OrgScopedModel


class ProviderConfig(OrgScopedModel):
    """El proveedor de IA de la organización (fase 13a). Apagada por defecto: sin fila,
    no hay IA. Dirección, modelo y llave van cifrados con la llave del servidor (contexto
    ia:<org>), como los canales de aviso: el servidor llama al proveedor en modo estándar."""

    enabled = models.BooleanField(default=False)
    kind = models.CharField(max_length=20)  # openai | anthropic
    config_env: Any = models.BinaryField()
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _("proveedor de IA")
        verbose_name_plural = _("proveedores de IA")
        constraints = (models.UniqueConstraint(fields=("organization",), name="ia_una_por_org"),)

    def __str__(self) -> str:
        return self.kind
