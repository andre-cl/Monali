"""Expediente (capa B). Todo lo clínico llega YA CIFRADO por el cliente: aquí
solo hay sobres, fechas y relaciones. La llave vive en apps.crypto (RecordKey, record_uid)."""

import uuid
from typing import Any

from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.orgs.scope import OrgScopedModel


class Record(OrgScopedModel):
    uid = models.UUIDField(unique=True)  # = RecordKey.record_uid
    # Terapeuta responsable: con un admin, el único que puede compartir, quitar acceso o rotar.
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now)
    # Se marca al suprimir a un paciente de un expediente compartido: queda oculto para todos
    # (no se puede "desver" lo de quien ejerció ARCO) y se borra con el último paciente.
    blocked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = _("expediente")
        verbose_name_plural = _("expedientes")

    def __str__(self) -> str:
        return f"expediente {self.uid}"


class RecordPatient(OrgScopedModel):
    """Un expediente puede ser de varios pacientes (pareja, familia)."""

    record = models.ForeignKey(Record, on_delete=models.CASCADE, related_name="links")
    patient = models.ForeignKey("patients.Patient", on_delete=models.CASCADE, related_name="record_links")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["record", "patient"], name="paciente_en_expediente_unico")
        ]


class ShareNotice(OrgScopedModel):
    """«Te compartieron un expediente»: la campana de Mi día lo avisa hasta que quien
    lo recibe lo ve, y entonces se borra. Sin nombres: se leen de la capa A al listar."""

    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    record = models.ForeignKey(Record, on_delete=models.CASCADE, related_name="+")
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = _("aviso de expediente compartido")
        verbose_name_plural = _("avisos de expedientes compartidos")
        constraints = [models.UniqueConstraint(fields=["user", "record"], name="aviso_compartido_unico")]
        indexes = [models.Index(fields=["user", "created_at"])]

    def __str__(self) -> str:
        return str(self.uid)


class Section(models.TextChoices):
    HISTORIA = "historia", _("Historia clínica")
    DIAGNOSTICOS = "diagnosticos", _("Diagnósticos")
    MEDICACION = "medicacion", _("Medicación")
    CONTACTOS = "contactos_emergencia", _("Contactos de emergencia")
    CONSENTIMIENTOS = "consentimientos", _("Consentimientos")
    SIGUIENTE_SESION = "siguiente_sesion", _("Para la siguiente sesión")


class RecordEntry(OrgScopedModel):
    """Una versión de una sección. Solo inserción: editar = versión nueva (NOM-004)."""

    record = models.ForeignKey(Record, on_delete=models.CASCADE, related_name="entries")
    section = models.CharField(max_length=30, choices=Section.choices)
    version = models.PositiveIntegerField()
    env: Any = models.BinaryField()
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["record", "section", "version"], name="version_de_seccion_unica")
        ]

    def save(self, *args: Any, **kwargs: Any) -> None:
        if self.pk is not None:
            raise ValueError("Las secciones del expediente son de solo inserción.")
        super().save(*args, **kwargs)


class Note(OrgScopedModel):
    """Nota de sesión. Borrador (se reescribe con `rev` siguiente) -> firmada (inmutable).

    Inmutable en tres capas: la API (409), el ORM (save/delete lanzan) y la base (trigger,
    apps/records/triggers.py). La única excepción es la supresión ARCO: el trigger deja borrar una
    firmada cuando su expediente ya está marcado con blocked_at (apps/records/signals.py).
    """

    uid = models.UUIDField(unique=True)  # lo genera el cliente: va en el contexto del sobre
    record = models.ForeignKey(Record, on_delete=models.CASCADE, related_name="notes")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    # La versión con la que se escribió; las versiones de plantilla nunca cambian.
    template_version = models.ForeignKey(
        "templates_engine.TemplateVersion", on_delete=models.PROTECT, related_name="+"
    )
    rev = models.PositiveIntegerField()
    env: Any = models.BinaryField()
    has_alert = models.BooleanField(default=False)  # solo sí/no; cuál alerta va cifrada
    signed_at = models.DateTimeField(null=True, blank=True)
    env_sha256 = models.CharField(max_length=64, blank=True)
    # Firma Ed25519 del autor sobre signing.note_message_v2(...) (v1 si no cubre adjuntos).
    # Nula solo en datos sintéticos (seed).
    author_signature: Any = models.BinaryField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = _("nota")
        verbose_name_plural = _("notas")
        indexes = [
            # La última firmada de cada expediente (alertas del tablero y de Mi día).
            models.Index(
                fields=["record", "signed_at"],
                name="records_note_firmadas_idx",
                condition=models.Q(signed_at__isnull=False),
            ),
            # Mis borradores, el más reciente primero (tablero y Mi día). signed_at va primero
            # aunque siempre sea nulo: con dos igualdades SQLite lo prefiere al de abajo aun sin
            # estadísticas (si no, recorría mis 125,000 notas).
            models.Index(
                fields=["signed_at", "author", "updated_at"],
                name="records_note_borradores_idx",
                condition=models.Q(signed_at__isnull=True),
            ),
            # Mis firmadas, la más reciente primero. Lo usaba «Recientes» de Mi día, que ya no existe;
            # shortcut: se deja para no migrar ahora, quitarlo cuando se toque la tabla de notas.
            # Parcial a propósito: uno completo por autor lo usaban consultas que piden «o las
            # escribí yo» y recorrían todas mis notas.
            models.Index(
                fields=["author", "updated_at"],
                name="records_note_mis_firmadas_idx",
                condition=models.Q(signed_at__isnull=False),
            ),
        ]

    def __str__(self) -> str:
        return str(self.uid)

    def save(self, *args: Any, **kwargs: Any) -> None:
        if self.pk is not None and Note.unscoped.filter(pk=self.pk, signed_at__isnull=False).exists():
            raise ValueError("Una nota firmada no se modifica; agrega un anexo.")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        if self.signed_at is not None:
            raise ValueError("Una nota firmada no se borra; agrega un anexo.")
        return super().delete(*args, **kwargs)


class NoteAddendum(OrgScopedModel):
    """Anexo fechado a una nota firmada. Solo inserción (también por trigger)."""

    uid = models.UUIDField(unique=True)  # lo genera el cliente
    note = models.ForeignKey(Note, on_delete=models.CASCADE, related_name="addenda")
    env: Any = models.BinaryField()
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = _("anexo")
        verbose_name_plural = _("anexos")
        ordering = ("created_at", "id")

    def __str__(self) -> str:
        return str(self.uid)

    def save(self, *args: Any, **kwargs: Any) -> None:
        if self.pk is not None:
            raise ValueError("Los anexos son de solo inserción.")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValueError("Los anexos son de solo inserción.")


class Attachment(OrgScopedModel):
    """Adjunto cifrado por el cliente. El archivo vive en MONALI_ADJUNTOS_DIR, opaco.

    Suelto (del expediente), de un borrador de nota o de un anexo (fase 9a). Los de una
    nota firmada no cambian ni se borran: API (409), ORM y trigger (apps/records/triggers.py), con
    la misma excepción ARCO que las notas. Archivar (NOM-004: no se borra) es marcar `archived_at`.
    """

    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    record = models.ForeignKey(Record, on_delete=models.CASCADE, related_name="attachments")
    # CASCADE y no SET_NULL: borrar un borrador se lleva sus adjuntos sin hacer UPDATE.
    note = models.ForeignKey(
        Note, on_delete=models.CASCADE, null=True, blank=True, related_name="attachments"
    )
    addendum = models.ForeignKey(
        NoteAddendum, on_delete=models.CASCADE, null=True, blank=True, related_name="attachments"
    )
    path = models.CharField(max_length=200)
    meta_env: Any = models.BinaryField()  # nombre y tipo, cifrados
    # Firma Ed25519 de quien lo sube sobre signing.attachment_message(...). Nula en los
    # anteriores y en datos sintéticos. La firma de su nota cubre esta firma.
    author_signature: Any = models.BinaryField(null=True, blank=True)
    size = models.PositiveIntegerField()
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now)
    archived_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("id",)
        constraints = [
            models.CheckConstraint(
                condition=models.Q(note__isnull=True) | models.Q(addendum__isnull=True),
                name="adjunto_de_nota_o_de_anexo",
            )
        ]

    def _signed_note(self) -> bool:
        if self.note_id is None:
            return False
        ids = {self.note_id}
        if self.pk is not None:  # también la nota que tenía guardada
            ids |= set(Attachment.unscoped.filter(pk=self.pk).values_list("note_id", flat=True))
        return Note.unscoped.filter(pk__in=ids, signed_at__isnull=False).exists()

    def save(self, *args: Any, **kwargs: Any) -> None:
        if self._signed_note():
            raise ValueError("La nota ya está firmada: sus adjuntos no cambian. Usa un anexo.")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        if self._signed_note():
            raise ValueError("La nota ya está firmada: sus adjuntos no cambian. Usa un anexo.")
        return super().delete(*args, **kwargs)


class Consent(OrgScopedModel):
    """Consentimiento firmado (fase 9b), en sesión, en papel o por link (9c).
    El texto que vio el paciente, su nombre y su trazo van en el sobre; en claro, el tipo y el
    hash del texto.

    No cambia ni se borra: API (409), ORM y trigger (apps/records/triggers.py), con la excepción
    ARCO de siempre. Lo único que cambia es `revoked_at`, una sola vez: de vacío a la fecha en
    que se revocó. Se revoca con un UPDATE condicionado (consents.py), no con save()."""

    class Kind(models.TextChoices):
        TRATAMIENTO = "tratamiento", _("Tratamiento")
        AVISO_PRIVACIDAD = "aviso_privacidad", _("Aviso de privacidad")
        USO_IA = "uso_ia", _("Uso de IA")
        GRABACION = "grabacion", _("Grabación de sesión")

    class Method(models.TextChoices):
        SESION = "sesion", _("En sesión")
        PAPEL = "papel", _("En papel")
        LINK = "link", _("Por link")

    uid = models.UUIDField(unique=True)  # lo genera el cliente: va en el contexto del sobre
    record = models.ForeignKey(Record, on_delete=models.CASCADE, related_name="consents")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    method = models.CharField(max_length=10, choices=Method.choices)
    # En sesión: la plantilla con la que se llenó el texto. En papel no hay.
    template_version = models.ForeignKey(
        "templates_engine.TemplateVersion", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    text_sha256 = models.CharField(max_length=64, blank=True)  # del texto que vio el paciente
    env: Any = models.BinaryField()  # {texto, nombre, trazo} o, en papel, {nombre}
    # UUID y no FK, como en Result: un SET_NULL sería un UPDATE que el trigger prohíbe.
    attachment_uid = models.UUIDField(null=True, blank=True)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    signed_at = models.DateTimeField(default=timezone.now)
    revoked_at = models.DateTimeField(null=True, blank=True)
    # Por link (fase 9c): desde dónde firmó el paciente. En sesión y en papel, vacíos.
    ip = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=300, blank=True)

    @classmethod
    def current(cls, record: Record, kind: str) -> bool:
        """¿Hay un consentimiento de ese tipo sin revocar? (IA: uso_ia; transcripción: grabacion)."""
        return cls.unscoped.filter(record=record, kind=kind, revoked_at__isnull=True).exists()

    class Meta:
        verbose_name = _("consentimiento")
        verbose_name_plural = _("consentimientos")
        ordering = ("signed_at", "id")

    def __str__(self) -> str:
        return str(self.uid)

    def save(self, *args: Any, **kwargs: Any) -> None:
        if self.pk is not None:
            raise ValueError("Un consentimiento firmado no cambia; solo se revoca.")
        super().save(*args, **kwargs)

    def delete(self, *args: Any, **kwargs: Any) -> tuple[int, dict[str, int]]:
        raise ValueError("Un consentimiento firmado no cambia; solo se revoca.")


class PatientTask(OrgScopedModel):
    """Tarea para el paciente. La descripción va cifrada; fecha, estado y envío en claro
    (el tablero y, en la fase 10, los recordatorios los necesitan)."""

    class Status(models.TextChoices):
        PENDIENTE = "pendiente", _("Pendiente")
        HECHA = "hecha", _("Hecha")
        CANCELADA = "cancelada", _("Cancelada")

    uid = models.UUIDField(unique=True)  # lo genera el cliente
    record = models.ForeignKey(Record, on_delete=models.CASCADE, related_name="tasks")
    patient = models.ForeignKey(
        "patients.Patient", on_delete=models.CASCADE, null=True, blank=True, related_name="+"
    )
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    rev = models.PositiveIntegerField()
    env: Any = models.BinaryField()
    due_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDIENTE)
    send_to_patient = models.BooleanField(default=False)  # lo usará la fase 10
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = _("tarea")
        verbose_name_plural = _("tareas")

    def __str__(self) -> str:
        return str(self.uid)
