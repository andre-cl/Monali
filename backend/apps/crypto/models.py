"""Dónde vive cada llave. Ninguna se guarda en claro: solo sobres (apps/crypto/envelope.py)."""

from typing import Any

from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.orgs.scope import OrgScopedModel


class UserKeys(models.Model):
    """Paquete de llaves que el cliente sube al darse de alta."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="keys")
    kdf_salt: Any = models.BinaryField()
    kdf_ops = models.PositiveIntegerField()
    kdf_mem = models.PositiveBigIntegerField()
    public_key: Any = models.BinaryField()
    private_key_env: Any = models.BinaryField()  # privada X25519 cifrada con la llave de cifrado
    recovery_env: Any = models.BinaryField()  # la misma privada, cifrada con la llave de recuperación
    # Pública Ed25519; la privada se deriva de la X25519 (signing.py). Nula en cuentas anteriores
    # a la fase 6c hasta que su navegador la sube (POST /api/crypto/firma).
    sign_public_key: Any = models.BinaryField(null=True, blank=True)
    # Firma de public_key con la llave de firma (signing.public_key_message). Nula en cuentas
    # anteriores hasta que su navegador la sube (POST /api/crypto/firma).
    public_key_signature: Any = models.BinaryField(null=True, blank=True)
    recovery_verifier_hash = models.CharField(max_length=64)
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = _("llaves de usuario")
        verbose_name_plural = _("llaves de usuario")

    def __str__(self) -> str:
        return f"llaves de {self.user_id}"


class OrgKey(OrgScopedModel):
    """La llave vigente de la organización. Una por organización; rotar la reemplaza."""

    key_id = models.CharField(max_length=100, unique=True)
    server_env: Any = models.BinaryField(null=True)  # copia con la llave maestra; None en modo E2E
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = _("llave de organización")
        verbose_name_plural = _("llaves de organización")
        constraints = [models.UniqueConstraint(fields=["organization"], name="una_llave_por_organizacion")]


class OrgKeyGrant(OrgScopedModel):
    """La llave de organización en una sealed box para un miembro."""

    org_key = models.ForeignKey(OrgKey, on_delete=models.CASCADE, related_name="grants")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    env: Any = models.BinaryField()
    # Firma Ed25519 de quien entrega sobre (key_id, destinatario, sobre). signed_by nulo = la firmó
    # el servidor (modo estándar); en E2E el navegador no acepta entregas sin firma de una persona.
    signature: Any = models.BinaryField(null=True, blank=True)
    signed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta:
        constraints = [models.UniqueConstraint(fields=["org_key", "user"], name="entrega_org_unica")]


class RecordKey(OrgScopedModel):
    """Una versión de la llave de un expediente. Revocar crea una versión nueva para lo que venga."""

    record_uid = models.UUIDField(db_index=True)  # la fase 3 liga el paciente a este id
    version = models.PositiveIntegerField()
    key_id = models.CharField(max_length=100, unique=True)
    org_env: Any = models.BinaryField(null=True)  # copia con la llave de organización (opcional)
    # Alguien que ya no debe leer pudo tener esta llave: no se escribe con ella hasta que un
    # cliente suba la versión siguiente (fase 3, pendiente heredado de la fase 2).
    rotation_needed = models.BooleanField(default=False)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = _("llave de expediente")
        verbose_name_plural = _("llaves de expediente")
        constraints = [models.UniqueConstraint(fields=["record_uid", "version"], name="version_unica")]


class RecordKeyGrant(OrgScopedModel):
    """Una versión de la llave de expediente en una sealed box para un usuario con acceso."""

    record_key = models.ForeignKey(RecordKey, on_delete=models.CASCADE, related_name="grants")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    env: Any = models.BinaryField()
    # Firma Ed25519 de quien entrega sobre (key_id, destinatario, sobre). signed_by nulo = la firmó
    # el servidor (modo estándar); en E2E el navegador no acepta entregas sin firma de una persona.
    signature: Any = models.BinaryField(null=True, blank=True)
    signed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["record_key", "user"], name="entrega_expediente_unica")
        ]


class ImportedSigner(models.Model):
    """Pública de firma de un autor de otra instancia (usuario histórico, inactivo y sin membresía).

    Sus notas y adjuntos firmados siguen verificando: `services.sign_key_of` la usa si no hay UserKeys."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    sign_public_key = models.BinaryField()

    class Meta:
        verbose_name = _("firmante importado")
        verbose_name_plural = _("firmantes importados")

    def __str__(self) -> str:
        return f"firmante importado {self.user_id}"
