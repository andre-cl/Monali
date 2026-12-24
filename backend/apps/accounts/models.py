import hashlib
import secrets
import time
from base64 import b32encode
from typing import Any, ClassVar
from urllib.parse import quote, urlencode

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.db import models, transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from django_otp.models import Device, ThrottlingMixin
from django_otp.oath import TOTP

from apps.crypto.master import decrypt_server, encrypt_server


class UserManager(BaseUserManager["User"]):
    def get_by_natural_key(self, username: str | None) -> "User":
        return self.get(email__iexact=username)

    def create_user(self, email: str, password: str | None = None, **extra: Any) -> "User":
        if not email:
            raise ValueError("El correo es obligatorio.")
        user = self.model(email=email.strip().lower(), **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user


class Grado(models.TextChoices):
    LICENCIATURA = "licenciatura", _("Licenciatura")
    ESPECIALIDAD = "especialidad", _("Especialidad")
    MAESTRIA = "maestria", _("Maestría")
    DOCTORADO = "doctorado", _("Doctorado")


ABREVIATURA: dict[str, Any] = {
    Grado.LICENCIATURA: _("Lic."),
    Grado.ESPECIALIDAD: _("Esp."),
    Grado.MAESTRIA: _("Mtría."),
    Grado.DOCTORADO: _("Doct."),
}


class CedulaDocs(models.TextChoices):
    TODAS = "todas", _("Todas")
    LICENCIATURA = "licenciatura", _("Solo la de licenciatura")
    MAYOR = "mayor", _("La de mayor grado")


class User(AbstractBaseUser):
    """Usuario propio: entra con su correo. Los permisos vienen del rol en cada organización."""

    email = models.EmailField(_("correo"), unique=True)
    full_name = models.CharField(_("nombre completo"), max_length=200, blank=True)
    # Capa A: sale en el encabezado de los PDF. El formato lo valida el paquete del país.
    # Es la de licenciatura; nombre y cédula se fijan una vez (apps/accounts/identity.py).
    professional_id = models.CharField(_("cédula profesional"), max_length=30, blank=True)
    cedula_documentos = models.CharField(
        _("cédula en documentos"), max_length=20, choices=CedulaDocs.choices, default=CedulaDocs.TODAS
    )
    is_active = models.BooleanField(_("activo"), default=True)
    date_joined = models.DateTimeField(_("fecha de alta"), default=timezone.now)
    # Los factores pueden existir sin pedirse: solo se exigen al entrar si el usuario lo enciende.
    require_2fa = models.BooleanField(_("pedir segundo factor al entrar"), default=False)

    objects: ClassVar[UserManager] = UserManager()

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"

    class Meta:
        verbose_name = _("usuario")
        verbose_name_plural = _("usuarios")

    def __str__(self) -> str:
        return self.email

    def cedulas(self) -> list[tuple[str, str]]:
        """(grado, número) de menor a mayor grado; la licenciatura primero."""
        extra = sorted(self.postgrados.all(), key=lambda c: (Grado.values.index(c.grado), c.pk))
        lic = [(Grado.LICENCIATURA.value, self.professional_id)] if self.professional_id else []
        return lic + [(c.grado, c.numero) for c in extra]

    def cedula_para_documentos(self) -> str:
        """El texto de la cédula en PDF y consentimientos, según la preferencia del usuario."""
        todas = self.cedulas()
        if self.cedula_documentos == CedulaDocs.LICENCIATURA:
            todas = todas[:1] if todas[:1] and todas[0][0] == Grado.LICENCIATURA else []
        elif self.cedula_documentos == CedulaDocs.MAYOR:
            todas = todas[-1:]
        if todas == [(Grado.LICENCIATURA.value, self.professional_id)]:
            return self.professional_id  # una sola de licenciatura: el número solo, como siempre
        return " · ".join(f"{numero} ({ABREVIATURA[grado]})" for grado, numero in todas)


class Cedula(models.Model):
    """Cédula de posgrado. Solo se agregan: ni se editan ni se borran desde la app."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="postgrados")
    grado = models.CharField(_("grado"), max_length=20, choices=Grado.choices)
    numero = models.CharField(_("número"), max_length=30)
    created_at = models.DateTimeField(_("alta"), auto_now_add=True)

    class Meta:
        verbose_name = _("cédula de posgrado")
        verbose_name_plural = _("cédulas de posgrado")
        constraints = [models.UniqueConstraint(fields=["user", "numero"], name="cedula_unica_por_usuario")]

    def __str__(self) -> str:
        return self.numero


class BackupCodeDevice(ThrottlingMixin, Device):
    """Códigos de respaldo de un solo uso. Guarda solo su hash (los StaticToken de django-otp
    van en claro)."""

    code_hashes = models.JSONField(default=list)

    class Meta:
        verbose_name = _("códigos de respaldo")
        verbose_name_plural = _("códigos de respaldo")

    @staticmethod
    def _hash(code: str) -> str:
        # Los códigos son aleatorios (40 bits) y con límite de intentos: basta SHA-256 sin sal.
        return hashlib.sha256(code.replace("-", "").strip().lower().encode()).hexdigest()

    def get_throttle_factor(self) -> int:
        return 1

    def generate(self, count: int = 10) -> list[str]:
        codes = [secrets.token_hex(5) for _ in range(count)]
        self.code_hashes = [self._hash(code) for code in codes]
        self.confirmed = True
        self.save()
        return [f"{code[:5]}-{code[5:]}" for code in codes]

    def verify_token(self, token: str) -> bool:
        with transaction.atomic():
            # Releer con candado: dos peticiones simultáneas no pueden gastar el mismo código.
            fresh = BackupCodeDevice.objects.select_for_update().get(pk=self.pk)
            allowed, _info = fresh.verify_is_allowed()
            if not allowed:
                return False
            digest = self._hash(str(token))
            if digest not in fresh.code_hashes:
                fresh.throttle_increment()
                return False
            fresh.code_hashes.remove(digest)
            fresh.throttle_reset(commit=False)
            fresh.save()
        self.refresh_from_db()
        return True


class WebAuthnDevice(Device):
    """Llave de acceso (passkey) registrada con py_webauthn. Se verifica fuera de verify_token."""

    # Anotados como Any: Device no tiene tipos y el plugin de mypy no infiere los campos.
    credential_id: Any = models.BinaryField(unique=True)
    public_key: Any = models.BinaryField()
    sign_count: Any = models.PositiveBigIntegerField(default=0)

    class Meta:
        verbose_name = _("llave de acceso")
        verbose_name_plural = _("llaves de acceso")

    def verify_token(self, token: str) -> bool:
        return False


class TOTPDevice(ThrottlingMixin, Device):
    """App de autenticación (TOTP). Como el de django-otp, pero con el secreto cifrado con la
    llave maestra del servidor: quien copie la base no puede generar códigos."""

    key_env: Any = models.BinaryField()
    last_t: Any = models.BigIntegerField(default=-1)
    drift: Any = models.SmallIntegerField(default=0)

    step = 30
    t0 = 0
    digits = 6
    tolerance = 1

    class Meta:
        verbose_name = _("app de autenticación")
        verbose_name_plural = _("apps de autenticación")

    def _context(self) -> str:
        return f"totp:{self.user_id}"

    @classmethod
    def create_for(cls, user: User) -> "TOTPDevice":
        device = cls(user=user, name="TOTP", confirmed=False)
        device.key_env = encrypt_server(secrets.token_bytes(20), f"totp:{user.pk}")
        device.save()
        return device

    @property
    def bin_key(self) -> bytes:
        return decrypt_server(bytes(self.key_env), self._context())

    @property
    def config_url(self) -> str:
        label = quote(f"Monali:{self.user.email}")
        secret = b32encode(self.bin_key).decode().rstrip("=")
        query = urlencode({"secret": secret, "issuer": "Monali", "digits": self.digits, "period": self.step})
        return f"otpauth://totp/{label}?{query}"

    def get_throttle_factor(self) -> int:
        return 1

    def verify_token(self, token: str) -> bool:
        # Igual que django_otp.plugins.otp_totp: espera exponencial y sin reusar un código.
        allowed, _info = self.verify_is_allowed()
        if not allowed:
            return False
        try:
            code = int(token)
        except (TypeError, ValueError):
            code = None
        totp = TOTP(self.bin_key, self.step, self.t0, self.digits, self.drift)
        totp.time = time.time()
        if code is None or not totp.verify(code, self.tolerance, self.last_t + 1):
            self.throttle_increment()
            return False
        self.last_t = totp.t()
        self.drift = totp.drift
        self.throttle_reset(commit=False)
        self.save()
        return True
