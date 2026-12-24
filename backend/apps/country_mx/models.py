from django.db import models
from django.utils.translation import gettext_lazy as _


class CieCode(models.Model):
    """Catálogo CIE (público, en claro). La CIE-11 viene incluida (apps/country_mx/cie.py); la
    CIE-10 se importa con monali_importar_cie porque su licencia no permite incluirla."""

    class Version(models.TextChoices):
        CIE10 = "cie10", "CIE-10"
        CIE11 = "cie11", "CIE-11"

    version = models.CharField(max_length=5, choices=Version.choices)
    code = models.CharField(_("clave"), max_length=20)
    description = models.CharField(_("descripción"), max_length=500)
    uri = models.CharField(max_length=200, blank=True)  # la licencia de la CIE-11 la exige junto a la clave

    class Meta:
        verbose_name = _("diagnóstico CIE")
        verbose_name_plural = _("catálogo CIE")
        constraints = [models.UniqueConstraint(fields=["version", "code"], name="clave_cie_unica")]

    def __str__(self) -> str:
        return f"{self.code} {self.description}"
