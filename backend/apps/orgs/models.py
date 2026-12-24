from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.orgs.scope import OrgScopedModel


def _default_country() -> str:
    # Función y no el valor: cambiar MONALI_PAIS no debe generar una migración nueva.
    return str(settings.COUNTRY)


class Organization(models.Model):
    class Mode(models.TextChoices):
        MONO = "mono", _("Un solo profesionista")
        MULTI = "multi", _("Varios usuarios")

    class Ownership(models.TextChoices):
        CLINIC = "clinic", _("El paciente pertenece a la clínica")
        THERAPIST = "therapist", _("El paciente pertenece al terapeuta")

    class Encryption(models.TextChoices):
        STANDARD = "standard", _("Estándar (el servidor guarda una copia de la llave)")
        E2E = "e2e", _("De extremo a extremo")

    name = models.CharField(_("nombre"), max_length=200)
    mode = models.CharField(_("modo"), max_length=10, choices=Mode.choices, default=Mode.MONO)
    require_2fa = models.BooleanField(_("segundo factor obligatorio"), default=False)
    encryption = models.CharField(
        _("cifrado"), max_length=10, choices=Encryption.choices, default=Encryption.STANDARD
    )
    # "clinic": cada llave de expediente lleva copia con la llave de organización, así un
    # administrador puede reasignar pacientes. "therapist": solo quienes tienen entrega.
    patient_ownership = models.CharField(
        _("propiedad de los pacientes"), max_length=10, choices=Ownership.choices, default=Ownership.CLINIC
    )
    # Años de conservación desde la última atención; vacío = lo que marca el país (NOM-004: 5).
    retention_years = models.PositiveSmallIntegerField(_("años de conservación"), null=True, blank=True)
    # En E2E, quitar a un miembro exige que un cliente rote la llave de organización.
    key_rotation_pending = models.BooleanField(_("rotación de llave pendiente"), default=False)
    # Zona de la agenda: las reglas semanales ("lunes de 9 a 18") se leen en esta zona.
    time_zone = models.CharField(_("zona horaria"), max_length=64, default=settings.TIME_ZONE)
    # Paquete apps/country_xx. MONALI_PAIS solo da el valor por defecto del asistente.
    country = models.CharField(_("país"), max_length=2, default=_default_country)
    # Claves de pruebas y funciones ("remota") apagadas para todos (fase 8b).
    pruebas_desactivadas = models.JSONField(_("pruebas desactivadas"), default=list, blank=True)
    # Dirección de la página pública de reserva: /r/<booking_slug> (fase 10a). Vacía = apagada.
    booking_slug = models.CharField(_("dirección de reservas"), max_length=40, blank=True, default="")
    # Fase 10b: horas mínimas para que el paciente cancele o reprograme (0 = siempre),
    # dominios donde se puede incrustar la reserva (CORS) y reto ALTCHA al pedir.
    cancel_min_hours = models.PositiveSmallIntegerField(_("horas mínimas para cancelar"), default=24)
    booking_origins = models.JSONField(_("dominios autorizados"), default=list, blank=True)
    booking_altcha = models.BooleanField(_("reto ALTCHA al pedir cita"), default=False)
    # Hasta cuántos meses adelante se puede pedir o reprogramar en línea (la agenda interna no tiene límite).
    booking_months = models.PositiveSmallIntegerField(_("meses de reserva en línea"), default=3)
    # Fase 12e: color de marca #rrggbb (vacío = morado de Monali) y logo PNG/JPEG.
    # No es dato clínico: va sin cifrar.
    brand_color = models.CharField(_("color de marca"), max_length=7, blank=True, default="")
    logo = models.BinaryField(_("logo"), null=True, blank=True)
    logo_mime = models.CharField(_("tipo del logo"), max_length=20, blank=True, default="")
    created_at = models.DateTimeField(_("fecha de alta"), default=timezone.now)

    class Meta:
        verbose_name = _("organización")
        verbose_name_plural = _("organizaciones")
        constraints = [
            models.UniqueConstraint(
                fields=["booking_slug"], condition=~models.Q(booking_slug=""), name="reservas_unica"
            )
        ]

    def __str__(self) -> str:
        return self.name


class Role(models.TextChoices):
    ADMIN = "admin", _("Administrador")
    TERAPEUTA = "terapeuta", _("Terapeuta")
    RECEPCIONISTA = "recepcionista", _("Recepcionista")
    SUPERVISOR = "supervisor", _("Supervisor")
    AUDITOR = "auditor", _("Auditor")


class Membership(OrgScopedModel):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="memberships")
    role = models.CharField(_("rol"), max_length=20, choices=Role.choices)
    # La que se propone al escribir una nota nueva; cada nota puede usar otra.
    default_template = models.ForeignKey(
        "templates_engine.Template", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    # Descanso mínimo entre dos citas de esta persona (agenda).
    buffer_minutes = models.PositiveSmallIntegerField(_("descanso entre citas (min)"), default=0)
    # Sí por omisión: así las agendas que ya existían no pierden horarios al actualizar.
    works_holidays = models.BooleanField(_("trabaja días festivos"), default=True)
    # Solo el hash del token del feed iCal: quien lea la base no puede suscribirse.
    ical_token_hash = models.CharField(max_length=64, blank=True, db_index=True)
    # Lo mismo que Organization.pruebas_desactivadas, solo para esta persona.
    pruebas_desactivadas = models.JSONField(_("pruebas desactivadas"), default=list, blank=True)
    # Acomodo de Inicio: [{id, x, y, w, h}]; vacío = el preset de su rol. Nunca datos.
    panel = models.JSONField(_("panel"), null=True, blank=True)
    # Guardar el audio de la sesión como adjunto cifrado (fase 13f); por omisión se descarta.
    guardar_audio = models.BooleanField(_("guardar el audio de las sesiones"), default=False)

    class Meta:
        verbose_name = _("membresía")
        verbose_name_plural = _("membresías")
        constraints = [models.UniqueConstraint(fields=["user", "organization"], name="membership_unica")]


class Invitation(OrgScopedModel):
    email = models.EmailField(_("correo"))
    role = models.CharField(_("rol"), max_length=20, choices=Role.choices)
    # Solo el hash: quien lea la base no puede usar invitaciones pendientes.
    token_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField(_("vence"))
    accepted_at = models.DateTimeField(_("aceptada"), null=True, blank=True)

    class Meta:
        verbose_name = _("invitación")
        verbose_name_plural = _("invitaciones")


class Location(OrgScopedModel):
    name = models.CharField(_("nombre"), max_length=200)
    address = models.CharField(_("dirección"), max_length=300, blank=True)

    class Meta:
        verbose_name = _("consultorio")
        verbose_name_plural = _("consultorios")


class Room(OrgScopedModel):
    location = models.ForeignKey(Location, on_delete=models.CASCADE, related_name="rooms")
    name = models.CharField(_("nombre"), max_length=200)

    class Meta:
        verbose_name = _("sala")
        verbose_name_plural = _("salas")
