"""Agenda (capa A, administrativa). La maneja la recepcionista, así que va en claro; no guarda
texto libre y el paciente es una FK a Patient (que sí va cifrado). Fechas en UTC.

Los choques de sala y de terapeuta los impide también la base (apps/scheduling/triggers.py),
no solo la aplicación: es lo que aguanta dos reservas al mismo tiempo.
"""

import uuid
from typing import Any

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.orgs.scope import OrgScopedModel


class AppointmentType(OrgScopedModel):
    class Modality(models.TextChoices):
        PRESENCIAL = "presencial", _("Presencial")
        EN_LINEA = "en_linea", _("En línea")
        AMBAS = "ambas", _("Presencial o en línea")  # cada cita lo decide: con sala o sin ella

    name = models.CharField(_("nombre"), max_length=100)
    duration_minutes = models.PositiveSmallIntegerField(_("duración (min)"))
    price = models.DecimalField(_("precio"), max_digits=10, decimal_places=2)  # moneda: CountryPack
    color = models.CharField(_("color"), max_length=7)  # #RRGGBB
    modality = models.CharField(
        _("modalidad"), max_length=10, choices=Modality.choices, default=Modality.PRESENCIAL
    )
    active = models.BooleanField(_("activo"), default=True)
    # La prueba que se aplica en esta cita (fase 8d). Decir cuál prueba no es un dato
    # clínico de nadie: puede ir en la capa A. El modo (papel o en línea) lo da la sala de la cita.
    assessment = models.ForeignKey(
        "templates_engine.Template", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    # Se ofrece en la página pública de reserva (fase 10a). Apagado: nada sale a internet sin querer.
    online_booking = models.BooleanField(_("se puede pedir en línea"), default=False)

    class Meta:
        verbose_name = _("tipo de cita")
        verbose_name_plural = _("tipos de cita")

    def __str__(self) -> str:
        return self.name


class AvailabilityRule(OrgScopedModel):
    """Horario semanal, en la zona de la organización. weekday: 0 = lunes."""

    therapist = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    weekday = models.PositiveSmallIntegerField(_("día"))
    start_time = models.TimeField(_("desde"))
    end_time = models.TimeField(_("hasta"))

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(end_time__gt=F("start_time")), name="horario_valido")
        ]

    def __str__(self) -> str:
        return f"{self.weekday} {self.start_time}-{self.end_time}"


class AvailabilityException(OrgScopedModel):
    class Kind(models.TextChoices):
        BLOQUEO = "bloqueo", _("No disponible (vacaciones, día festivo)")
        EXTRA = "extra", _("Horario extra")

    therapist = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    start = models.DateTimeField(_("desde"))
    end = models.DateTimeField(_("hasta"))
    kind = models.CharField(_("tipo"), max_length=10, choices=Kind.choices)

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(end__gt=F("start")), name="excepcion_valida")]

    def __str__(self) -> str:
        return f"{self.kind} {self.start}-{self.end}"


class AppointmentSeries(OrgScopedModel):
    """Citas recurrentes. Cada fecha es una Appointment propia (su estado, sus choques)."""

    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    rrule = models.CharField(max_length=200)  # p. ej. FREQ=WEEKLY;COUNT=10, en hora local
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now)

    def __str__(self) -> str:
        return self.rrule


class Appointment(OrgScopedModel):
    class Status(models.TextChoices):
        SOLICITADA = "solicitada", _("Solicitada")
        CONFIRMADA = "confirmada", _("Confirmada")
        CANCELADA = "cancelada", _("Cancelada")  # la única que libera el hueco
        NO_ASISTIO = "no_asistio", _("No asistió")
        COMPLETADA = "completada", _("Completada")

    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    therapist = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    # CASCADE: la supresión ARCO borra al paciente y con él sus citas.
    patient = models.ForeignKey("patients.Patient", on_delete=models.CASCADE, related_name="+")
    type = models.ForeignKey(AppointmentType, on_delete=models.PROTECT, related_name="+")
    room = models.ForeignKey("orgs.Room", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    start = models.DateTimeField(_("inicio"))
    end = models.DateTimeField(_("fin"))
    status = models.CharField(_("estado"), max_length=12, choices=Status.choices, default=Status.SOLICITADA)
    series = models.ForeignKey(
        AppointmentSeries, on_delete=models.SET_NULL, null=True, blank=True, related_name="appointments"
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(default=timezone.now)
    # El paciente confirmó que asistirá, con su folio (fase 10b).
    patient_confirmed_at = models.DateTimeField(_("asistencia confirmada"), null=True, blank=True)
    # Precio congelado al completar (fase 11a): los ingresos pasados no cambian si el tipo cambia.
    price = models.DecimalField(
        _("precio al completar"), max_digits=10, decimal_places=2, null=True, blank=True
    )

    class Meta:
        verbose_name = _("cita")
        verbose_name_plural = _("citas")
        constraints = [
            models.CheckConstraint(condition=Q(end__gt=F("start")), name="cita_fin_despues_de_inicio")
        ]
        indexes = [models.Index(fields=["therapist", "start"]), models.Index(fields=["room", "start"])]

    def __str__(self) -> str:
        return str(self.uid)


class BookingRequest(OrgScopedModel):
    """Una cita pedida desde la página pública (fase 10a). No es una Appointment: no
    hay paciente todavía. Aparta su hueco en la página pública mientras está pendiente; al
    aprobarla, la agenda elige al paciente y `book` la revisa como a cualquier cita."""

    class Status(models.TextChoices):
        PENDIENTE = "pendiente", _("Pendiente")
        APROBADA = "aprobada", _("Aprobada")
        RECHAZADA = "rechazada", _("Rechazada")
        CANCELADA = "cancelada", _("Cancelada")  # por el paciente, con su folio

    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    therapist = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    type = models.ForeignKey(AppointmentType, on_delete=models.CASCADE, related_name="+")
    start = models.DateTimeField(_("inicio"))
    end = models.DateTimeField(_("fin"))
    # Nombre, email y teléfono, cifrados con la llave del servidor (capa A, como Patient). Se
    # borra al aprobar (pasa al paciente) o al rechazar: no se guarda contacto de quien no es paciente.
    contact_env: Any = models.BinaryField(null=True)
    status = models.CharField(_("estado"), max_length=10, choices=Status.choices, default=Status.PENDIENTE)
    appointment = models.ForeignKey(
        Appointment, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    created_at = models.DateTimeField(default=timezone.now)
    # Con folio y código el paciente ve, confirma, cancela o reprograma (fase 10b). El
    # folio va en claro (se dicta por teléfono); del código solo el hash. Vacíos: anteriores a la 10b.
    folio = models.CharField(_("folio"), max_length=8, unique=True, null=True, blank=True)
    code_hash = models.CharField(max_length=64, blank=True, default="")
    failed_checks = models.PositiveSmallIntegerField(default=0)

    class Meta:
        verbose_name = _("solicitud de cita")
        verbose_name_plural = _("solicitudes de cita")
        indexes = [models.Index(fields=["therapist", "start"])]

    def __str__(self) -> str:
        return str(self.uid)


class BookingNotice(OrgScopedModel):
    """Lo que el paciente canceló o reprogramó con su folio: la campana de Mi día lo avisa hasta
    que alguien de la agenda lo ve. "Visto" es del consultorio, no de cada persona, y borra el aviso:
    no se guarda el nombre más de lo necesario."""

    class Kind(models.TextChoices):
        CANCELO = "cancelo", _("Canceló")
        REPROGRAMO = "reprogramo", _("Reprogramó")

    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    therapist = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    request = models.ForeignKey(BookingRequest, on_delete=models.CASCADE, related_name="+")
    kind = models.CharField(_("tipo"), max_length=10, choices=Kind.choices)
    before = models.DateTimeField(_("inicio anterior"))
    after = models.DateTimeField(_("inicio nuevo"), null=True, blank=True)
    # El nombre, cifrado como contact_env: la solicitud cancelada ya olvidó su contacto.
    name_env: Any = models.BinaryField()
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = _("aviso de la agenda")
        verbose_name_plural = _("avisos de la agenda")
        indexes = [models.Index(fields=["therapist", "created_at"])]

    def __str__(self) -> str:
        return str(self.uid)


class Payment(OrgScopedModel):
    """Anticipo o pago de una cita (fase 10f). Capa A: un monto no es texto clínico.
    No se edita ni se borra: si se equivoca el monto, se anula y se registra otro."""

    class Kind(models.TextChoices):
        ANTICIPO = "anticipo", _("anticipo")
        PAGO = "pago", _("pago")

    class Method(models.TextChoices):
        EFECTIVO = "efectivo", _("efectivo")
        TRANSFERENCIA = "transferencia", _("transferencia")
        TARJETA = "tarjeta", _("tarjeta")
        OTRO = "otro", _("otro")

    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    appointment = models.ForeignKey(Appointment, on_delete=models.PROTECT, related_name="pagos")
    number = models.PositiveIntegerField(_("número de recibo"))
    amount = models.DecimalField(_("monto"), max_digits=10, decimal_places=2)  # moneda: CountryPack
    kind = models.CharField(_("tipo"), max_length=10, choices=Kind.choices)
    method = models.CharField(_("método"), max_length=14, choices=Method.choices)
    paid_at = models.DateTimeField(_("pagado el"), default=timezone.now)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    voided_at = models.DateTimeField(_("anulado el"), null=True, blank=True)
    voided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta:
        verbose_name = _("pago")
        verbose_name_plural = _("pagos")
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="pago_monto_positivo"),
            models.UniqueConstraint(fields=["organization", "number"], name="pago_numero_unico_por_org"),
        ]

    def __str__(self) -> str:
        return f"recibo {self.number}"
