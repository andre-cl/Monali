"""Gastos del consultorio (fase 11b). Capa A: un concepto y un monto no son texto clínico."""

import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.orgs.scope import OrgScopedModel


class Expense(OrgScopedModel):
    class Category(models.TextChoices):
        RENTA = "renta", _("renta")
        SERVICIOS = "servicios", _("servicios")
        NOMINA = "nomina", _("nómina")
        MATERIAL = "material", _("material")
        HONORARIOS = "honorarios", _("honorarios")
        IMPUESTOS = "impuestos", _("impuestos")
        OTRO = "otro", _("otro")

    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    concept = models.CharField(_("concepto"), max_length=200)
    category = models.CharField(_("categoría"), max_length=12, choices=Category.choices)
    amount = models.DecimalField(_("monto"), max_digits=10, decimal_places=2)  # moneda: CountryPack
    date = models.DateField(_("fecha"))
    therapist = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    room = models.ForeignKey("orgs.Room", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    # Mensual: se repite cada mes desde `date` hasta `until` (o sin fin). Los agregados lo expanden.
    monthly = models.BooleanField(_("mensual"), default=False)
    until = models.DateField(_("hasta"), null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = _("gasto")
        verbose_name_plural = _("gastos")
        constraints = [
            models.CheckConstraint(condition=models.Q(amount__gt=0), name="gasto_monto_positivo"),
            models.CheckConstraint(
                condition=models.Q(until__isnull=True) | models.Q(until__gte=models.F("date")),
                name="gasto_hasta_despues_de_fecha",
            ),
        ]
