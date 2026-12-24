"""Resultados de pruebas (fase 8b). Como las notas: el cliente califica y cifra;
aquí solo hay el sobre, la versión de la prueba y si trae alerta (sí/no)."""

from typing import Any

from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.orgs.scope import OrgScopedModel


class Result(OrgScopedModel):
    """Una aplicación de una prueba. Solo inserción en tres capas: la API (409), el ORM y la base
    (apps/assessments/triggers.py), con la misma excepción ARCO que las notas firmadas."""

    class Origin(models.TextChoices):
        SESION = "sesion", _("En sesión")
        REMOTA = "remota", _("Remota")
        PAPEL = "papel", _("En papel")  # con el escaneo como adjunto cifrado (fase 8d)

    uid = models.UUIDField(unique=True)  # lo genera el cliente: va en el contexto del sobre
    record = models.ForeignKey("records.Record", on_delete=models.CASCADE, related_name="results")
    template_version = models.ForeignKey(
        "templates_engine.TemplateVersion", on_delete=models.PROTECT, related_name="+"
    )
    env: Any = models.BinaryField()  # {respuestas, puntajes, alertas}
    has_alert = models.BooleanField(default=False)  # cuál alerta va cifrada
    origin = models.CharField(max_length=10, choices=Origin.choices, default=Origin.SESION)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    applied_at = models.DateTimeField(default=timezone.now)
    # UUID y no FK: una FK con SET_NULL haría un UPDATE al borrar la cita o el adjunto, y
    # los triggers lo prohíben (la supresión ARCO de un paciente en un expediente de pareja fallaría).
    # Se validan al insertar: mismo expediente y misma organización.
    attachment_uid = models.UUIDField(null=True, blank=True)
    appointment_uid = models.UUIDField(null=True, blank=True, db_index=True)

    class Meta:
        verbose_name = _("resultado de prueba")
        verbose_name_plural = _("resultados de pruebas")

    def __str__(self) -> str:
        return str(self.uid)

    def save(self, *args: Any, **kwargs: Any) -> None:
        if self.pk is not None:
            raise ValueError("Los resultados de pruebas son de solo inserción.")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValueError("Los resultados de pruebas son de solo inserción.")


class RemoteLink(OrgScopedModel):
    """Link de un solo uso para que el paciente conteste desde su casa (fase 8c).

    Del token solo se guarda su hash. `public_key` es la pública X25519 del link, derivada en el
    navegador del terapeuta de la llave del expediente `record_key_id`: el paciente sella sus
    respuestas a ella y solo quien tiene esa llave las abre (en E2E, nunca el servidor)."""

    uid = models.UUIDField(unique=True)  # lo genera el cliente: entra en la derivación de la llave
    record = models.ForeignKey("records.Record", on_delete=models.CASCADE, related_name="remote_links")
    template_version = models.ForeignKey(
        "templates_engine.TemplateVersion", on_delete=models.PROTECT, related_name="+"
    )
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    token_hash = models.CharField(max_length=64, unique=True)
    record_key_id = models.CharField(max_length=255)
    public_key: Any = models.BinaryField()
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    appointment_uid = models.UUIDField(null=True, blank=True)  # pasa al resultado (fase 8d)

    class Meta:
        verbose_name = _("link de prueba remota")
        verbose_name_plural = _("links de pruebas remotas")

    def __str__(self) -> str:
        return str(self.uid)
