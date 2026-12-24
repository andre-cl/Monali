"""Organización, miembros e invitaciones, consultorios y el asistente de primer arranque."""

import hmac
import re
import secrets
import zoneinfo
from collections.abc import Callable
from datetime import timedelta
from typing import Any
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth import authenticate, get_user_model
from django.db import transaction
from django.db.models import ProtectedError
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.translation import gettext as _
from django_otp import devices_for_user
from ninja import Field, File, Router, Schema
from ninja.files import UploadedFile

from apps.accounts.identity import clean_identity
from apps.accounts.sessions import close_sessions
from apps.assessments.services import check_switches
from apps.audit.services import record
from apps.core_country import installed_countries
from apps.crypto.services import (
    CLINICAL_ROLES,
    InvalidBundleError,
    grant_org_key,
    register_user_keys,
    revoke_org_access,
    validate_access_key,
)
from apps.orgs.branding import meets_aa
from apps.orgs.models import Invitation, Location, Membership, Organization, Role, Room
from apps.orgs.permissions import DeniedError, public, requires
from apps.orgs.services import create_first_org, hash_token, setup_token
from apps.records.filetype import FileTypeError, check

router = Router(tags=["organización"])
setup_router = Router(tags=["primer arranque"])

INVITATION_DAYS = 7
LOGO_MAX_BYTES = 256 * 1024
LOGO_TYPES = ("image/png", "image/jpeg")  # sin SVG: puede llevar scripts


class OrgPatch(Schema):
    nombre: str | None = None
    modo: Organization.Mode | None = None
    requiere_2fa: bool | None = None
    propiedad: Organization.Ownership | None = None  # vale para los expedientes nuevos
    zona_horaria: str | None = None  # p. ej. America/Mexico_City (agenda)
    pruebas_desactivadas: list[str] | None = None  # claves de prueba y "remota" (fase 8b)
    reservas: str | None = None  # dirección de la página pública de reserva; "" la apaga (fase 10a)
    # Fase 10b: política de cancelación, dominios del widget (CORS) y reto ALTCHA.
    cancelacion_horas: int | None = Field(None, ge=0, le=720)
    dominios: list[str] | None = None
    altcha: bool | None = None
    reservas_meses: int | None = Field(None, ge=1, le=24)
    color: str | None = Field(None, pattern=r"^(#[0-9a-fA-F]{6})?$")  # "" = morado de Monali (fase 12e)


class RoleIn(Schema):
    rol: Role


class InvitationIn(Schema):
    email: str
    rol: Role


class AcceptIn(Schema):
    token: str
    nombre: str = ""
    cedula: str = ""
    # Usuario nuevo: su paquete de llaves (trae la llave de acceso). Ya registrado: su llave de acceso.
    llaves: dict[str, Any] | None = None
    acceso: str | None = None


class LocationIn(Schema):
    nombre: str
    direccion: str = ""


class LocationPatch(Schema):
    nombre: str | None = None
    direccion: str | None = None


class RoomIn(Schema):
    nombre: str


class SetupIn(Schema):
    token: str
    organizacion: str
    email: str
    llaves: dict[str, Any]
    nombre: str = ""
    cedula: str = ""
    modo: str = Organization.Mode.MONO
    cifrado: str = Organization.Encryption.STANDARD
    pais: str | None = None  # None = MONALI_PAIS
    requiere_2fa: bool = True  # ASVS B-02: una contraseña filtrada no basta para entrar


def _org(request: HttpRequest) -> Organization:
    org: Organization = request.membership.organization  # type: ignore[attr-defined]
    return org


def _conflict(message: str) -> DeniedError:
    return DeniedError(409, "conflicto", message)


def _valid[T](fn: Callable[..., T], *args: Any) -> T:
    """Un paquete de llaves inválido es un 400 con código, no un 500."""
    try:
        return fn(*args)
    except InvalidBundleError as exc:
        raise DeniedError(
            400, "llaves", _("El paquete de llaves no es válido (%(motivo)s).") % {"motivo": exc}
        ) from exc


def _delete_used(obj: Location | Room) -> None:
    try:
        obj.delete()
    except ProtectedError as exc:
        raise _conflict(_("Tiene citas en la agenda; cámbialas de sala primero.")) from exc


SLUG = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,38}[a-z0-9])$")


def _booking_slug(org: Organization, slug: str) -> str:
    """Va en la URL pública (/r/<dirección>): minúsculas, números y guiones; única en la instalación."""
    if slug and not SLUG.match(slug):
        raise DeniedError(
            400,
            "reservas",
            _("Usa de 3 a 40 minúsculas sin acentos, números y guiones (p. ej. mi-consultorio)."),
        )
    if slug and Organization.objects.filter(booking_slug=slug).exclude(pk=org.pk).exists():
        raise DeniedError(409, "reservas", _("Esa dirección ya está en uso."))
    return slug


MAX_ORIGINS = 20
# Solo host y puerto: el origen va tal cual a la CSP de /r/<dirección> (fase 10c).
NETLOC = re.compile(r"[a-z0-9.-]+(?::(\d{1,5}))?")


def _origins(origins: list[str]) -> list[str]:
    """Orígenes como los manda el navegador en `Origin`: esquema://host[:puerto], sin ruta."""
    clean = []
    for origin in origins[: MAX_ORIGINS + 1]:
        parts = urlsplit(origin.strip().lower())
        extra = parts.path.strip("/") or parts.query or parts.fragment
        host = NETLOC.fullmatch(parts.netloc)
        port_ok = host is not None and (host[1] is None or int(host[1]) <= 65535)
        if parts.scheme not in ("http", "https") or not port_ok or extra:
            raise DeniedError(
                400, "dominios", _("«%(o)s» no es un dominio válido. Usa https://ejemplo.mx.") % {"o": origin}
            )
        clean.append(f"{parts.scheme}://{parts.netloc}")
    if len(clean) > MAX_ORIGINS:
        raise DeniedError(400, "dominios", _("Hasta 20 dominios."))
    return sorted(set(clean))


def _brand_color(org: Organization, color: str) -> str:
    """Vacío vuelve al morado de Monali; cualquier otro debe contrastar con el texto del menú."""
    if color and not meets_aa(color):
        raise DeniedError(400, "color", _("El color no alcanza el contraste AA con el texto del menú."))
    return color.lower()


# Campo de OrgPatch -> (atributo del modelo, validador o None si se copia tal cual).
# Se recorre en el orden de OrgPatch, así los errores salen en el mismo orden que antes.
ORG_FIELDS: dict[str, tuple[str, Callable[[Organization, Any], Any] | None]] = {
    "nombre": ("name", None),
    "modo": ("mode", None),
    "requiere_2fa": ("require_2fa", None),
    "propiedad": ("patient_ownership", None),
    "zona_horaria": ("time_zone", None),
    "pruebas_desactivadas": ("pruebas_desactivadas", lambda org, v: check_switches(org.pk, v)),
    "reservas": ("booking_slug", _booking_slug),
    "cancelacion_horas": ("cancel_min_hours", None),
    "dominios": ("booking_origins", lambda org, v: _origins(v)),
    "altcha": ("booking_altcha", None),
    "reservas_meses": ("booking_months", None),
    "color": ("brand_color", _brand_color),
}


def _org_out(org: Organization) -> dict[str, Any]:
    return {
        "id": org.pk,
        "nombre": org.name,
        "modo": org.mode,
        "requiere_2fa": org.require_2fa,
        "propiedad": org.patient_ownership,
        "zona_horaria": org.time_zone,
        "pruebas_desactivadas": org.pruebas_desactivadas,
        "reservas": org.booking_slug,
        "cancelacion_horas": org.cancel_min_hours,
        "dominios": org.booking_origins,
        "altcha": org.booking_altcha,
        "reservas_meses": org.booking_months,
        "color": org.brand_color,
        "logo": bool(org.logo_mime),
        # Para armar el link de la página de reservas; vacía = el host con el que se entró.
        "url_publica": settings.PUBLIC_URL,
    }


def _location_out(loc: Location) -> dict[str, Any]:
    return {
        "id": loc.pk,
        "nombre": loc.name,
        "direccion": loc.address,
        "salas": [{"id": r.pk, "nombre": r.name} for r in loc.rooms.all()],
    }


# --- Organización ---


@router.get("")
@requires("org.ver")
def get_org(request: HttpRequest) -> dict[str, Any]:
    return _org_out(_org(request))


@router.patch("")
@requires("org.editar")
def update_org(request: HttpRequest, body: OrgPatch) -> dict[str, Any]:
    org = _org(request)
    # De multi a mono se pasa exportando e importando.
    if body.modo == Organization.Mode.MONO and Membership.objects.count() > 1:
        raise _conflict(
            _("Para volver a modo de un solo profesionista, la organización debe tener un solo miembro.")
        )
    if body.zona_horaria is not None and body.zona_horaria not in zoneinfo.available_timezones():
        raise DeniedError(400, "zona_horaria", _("Zona horaria desconocida."))
    changes = body.dict(exclude_none=True)
    for key, value in changes.items():
        attr, clean = ORG_FIELDS[key]
        setattr(org, attr, clean(org, value) if clean else value)
    org.save()
    record("org.editar", request=request, obj=org, data=changes)
    return _org_out(org)


@router.get("/logo")
@requires("org.ver")
def get_logo(request: HttpRequest) -> HttpResponse:
    org = Organization.objects.only("logo", "logo_mime").get(pk=_org(request).pk)
    if org.logo is None or not org.logo_mime:
        raise Http404
    response = HttpResponse(bytes(org.logo), content_type=org.logo_mime)
    response["X-Content-Type-Options"] = "nosniff"
    return response


@router.post("/logo")
@requires("org.editar")
def upload_logo(request: HttpRequest, archivo: File[UploadedFile]) -> dict[str, Any]:
    if archivo.size is None or archivo.size > LOGO_MAX_BYTES:
        raise DeniedError(413, "tamano", _("El logo pasa de 256 KB."))
    content = archivo.read()
    try:
        mime = check(archivo.name or "", content[:1024])
    except FileTypeError as exc:
        mime = str(exc)
    if mime not in LOGO_TYPES:
        raise DeniedError(400, "logo", _("El logo debe ser una imagen PNG o JPEG."))
    org = _org(request)
    Organization.objects.filter(pk=org.pk).update(logo=content, logo_mime=mime)
    org.logo_mime = mime
    record("org.logo", request=request, obj=org, data={"tipo": mime, "bytes": len(content)})
    return _org_out(org)


@router.delete("/logo")
@requires("org.editar")
def delete_logo(request: HttpRequest) -> dict[str, Any]:
    org = _org(request)
    Organization.objects.filter(pk=org.pk).update(logo=None, logo_mime="")
    org.logo_mime = ""
    record("org.logo", request=request, obj=org, data={"tipo": ""})
    return _org_out(org)


# --- Miembros e invitaciones ---


def _is_last_admin(member: Membership) -> bool:
    return member.role == Role.ADMIN and Membership.objects.filter(role=Role.ADMIN).count() == 1


def _locked(member_id: int) -> Membership:
    """El miembro y los administradores, con candado hasta el fin de la transacción: dos cambios
    de rol a la vez no pueden leer el mismo rol "anterior" (y quedar con la llave sin derecho)
    ni dejar a la organización sin administrador."""
    list(Membership.objects.select_for_update().filter(role=Role.ADMIN))
    member: Membership = get_object_or_404(Membership.objects.select_for_update(), pk=member_id)
    return member


@router.get("/miembros")
@requires("miembros.ver")
def list_members(request: HttpRequest) -> list[dict[str, Any]]:
    return [
        {"id": m.pk, "usuario": m.user_id, "email": m.user.email, "nombre": m.user.full_name, "rol": m.role}
        for m in Membership.objects.select_related("user").order_by("id")
    ]


@router.patch("/miembros/{member_id}")
@requires("miembros.editar")
def update_member(request: HttpRequest, member_id: int, body: RoleIn) -> dict[str, Any]:
    org = _org(request)
    with transaction.atomic():
        member = _locked(member_id)
        if body.rol != Role.ADMIN and _is_last_admin(member):
            raise _conflict(_("La organización necesita al menos un administrador."))
        was_clinical = member.role in CLINICAL_ROLES
        member.role = body.rol
        member.save()
        record("miembros.editar", request=request, obj=member, data={"rol": body.rol})
        # La llave de organización solo la tienen roles clínicos (ver MATRIX["clinica.llaves"]).
        if was_clinical and body.rol not in CLINICAL_ROLES:
            revoke_org_access(org, member.user, request)
        elif (
            not was_clinical
            and body.rol in CLINICAL_ROLES
            and org.encryption == Organization.Encryption.STANDARD
        ):
            grant_org_key(org, member.user, request)
        # En E2E, si gana acceso, un administrador le entrega la llave desde su navegador.
    return {"id": member.pk, "rol": member.role}


@router.delete("/miembros/{member_id}")
@requires("miembros.editar")
def remove_member(request: HttpRequest, member_id: int) -> dict[str, Any]:
    with transaction.atomic():
        member = _locked(member_id)
        if _is_last_admin(member):
            raise _conflict(_("La organización necesita al menos un administrador."))
        record("miembros.baja", request=request, obj=member, data={"usuario": member.user_id})
        member.delete()
        # Sin su entrega y con la llave rotada, no podrá abrir lo que se cree después.
        revoke_org_access(_org(request), member.user, request)
    close_sessions(member.user)  # ASVS B-03: quien sale ya no sigue dentro
    return {}


@router.post("/miembros/{member_id}/cerrar-sesiones")
@requires("miembros.editar")
def close_member_sessions(request: HttpRequest, member_id: int) -> dict[str, int]:
    """ASVS V7.4.5: p. ej. una laptop perdida con la sesión abierta. Sigue siendo miembro."""
    member = get_object_or_404(Membership.objects.select_related("user"), pk=member_id)
    closed = close_sessions(member.user)
    record(
        "miembros.sesiones_cerradas", request=request, data={"usuario": member.user_id, "cerradas": closed}
    )
    return {"cerradas": closed}


@router.post("/miembros/{member_id}/reiniciar-factores")
@requires("miembros.editar")
def reset_member_factors(request: HttpRequest, member_id: int) -> dict[str, Any]:
    """ASVS B-18 (V6.4.4): perdió celular y códigos de respaldo. El administrador confirma su
    identidad fuera de Monali (en persona o por teléfono); al volver a entrar con su contraseña,
    la persona inscribe un factor nuevo. Quien tuviera su sesión queda fuera."""
    member = get_object_or_404(Membership.objects.select_related("user"), pk=member_id)
    if member.user_id == request.user.pk:
        raise _conflict(_("Tus propios factores se cambian en «Mi cuenta»."))
    user: Any = member.user
    with transaction.atomic():
        for device in devices_for_user(user, confirmed=None):
            device.delete()
        user.require_2fa = False
        user.save(update_fields=["require_2fa"])
        record("miembros.factores_reiniciados", request=request, data={"usuario": user.pk})
    close_sessions(user)
    return {}


@router.post("/invitaciones")
@requires("miembros.invitar")
def invite(request: HttpRequest, body: InvitationIn) -> dict[str, Any]:
    if _org(request).mode != Organization.Mode.MULTI:
        raise _conflict(_("Activa el modo de varios usuarios para invitar."))
    token = secrets.token_urlsafe(32)
    invitation = Invitation.objects.create(
        organization=_org(request),
        email=body.email.strip().lower(),
        role=body.rol,
        token_hash=hash_token(token),
        expires_at=timezone.now() + timedelta(days=INVITATION_DAYS),
    )
    record(
        "miembros.invitar", request=request, obj=invitation, data={"email": invitation.email, "rol": body.rol}
    )
    # Sin correo todavía: quien invita comparte el token (el canal de email llega con las notificaciones).
    return {"token": token, "vence": invitation.expires_at}


@router.post("/invitaciones/aceptar")
@public
def accept_invitation(request: HttpRequest, body: AcceptIn) -> dict[str, Any]:
    with transaction.atomic():
        invitation = (
            Invitation.unscoped.select_for_update()
            .filter(
                token_hash=hash_token(body.token), accepted_at__isnull=True, expires_at__gt=timezone.now()
            )
            .first()
        )
        if invitation is None:
            raise DeniedError(404, "invitacion", _("La invitación no existe, ya se usó o venció."))
        user_model = get_user_model()
        user = user_model.objects.filter(email__iexact=invitation.email).first()
        if user is None:
            # Quien atiende firma con su cédula; recepción y auditoría no la tienen.
            name, cedula = clean_identity(
                body.nombre, body.cedula, cedula_required=invitation.role in (Role.TERAPEUTA, Role.SUPERVISOR)
            )
            bundle = body.llaves or {}
            access = _valid(validate_access_key, bundle.get("acceso"))
            user = user_model.objects.create_user(
                invitation.email, access, full_name=name, professional_id=cedula
            )
            _valid(register_user_keys, user, bundle)
        elif authenticate(request, email=invitation.email, password=body.acceso or "") != user:
            raise DeniedError(401, "credenciales", _("Correo o contraseña incorrectos."))
        if Membership.unscoped.filter(user=user, organization_id=invitation.organization_id).exists():
            raise _conflict(_("Ya perteneces a esta organización."))
        member = Membership.unscoped.create(
            user=user, organization_id=invitation.organization_id, role=invitation.role
        )
        invitation.accepted_at = timezone.now()
        invitation.save()
        record("miembros.alta", actor_id=user.pk, organization_id=invitation.organization_id, obj=member)
        org = invitation.organization
        if org.encryption == Organization.Encryption.STANDARD:
            grant_org_key(org, user)
        # En E2E un administrador le entrega la llave desde su navegador (POST /api/crypto/org/entrega).
    return {}


@router.get("/invitaciones/{token}")
@public
def invitation_preview(request: HttpRequest, token: str) -> dict[str, Any]:
    """Para la pantalla de aceptar: a quién y a dónde invita, y si ya hay cuenta con ese correo.
    El token es el secreto: sin él no se sabe nada."""
    invitation = (
        Invitation.unscoped.select_related("organization")
        .filter(token_hash=hash_token(token), accepted_at__isnull=True, expires_at__gt=timezone.now())
        .first()
    )
    if invitation is None:
        raise DeniedError(404, "invitacion", _("La invitación no existe, ya se usó o venció."))
    return {
        "email": invitation.email,
        "organizacion": invitation.organization.name,
        "rol": invitation.role,
        "tiene_cuenta": get_user_model().objects.filter(email__iexact=invitation.email).exists(),
    }


# --- Consultorios y salas ---


@router.get("/consultorios")
@requires("consultorios.ver")
def list_locations(request: HttpRequest) -> list[dict[str, Any]]:
    return [_location_out(loc) for loc in Location.objects.prefetch_related("rooms").order_by("id")]


@router.post("/consultorios")
@requires("consultorios.editar")
def create_location(request: HttpRequest, body: LocationIn) -> dict[str, Any]:
    loc = Location.objects.create(organization=_org(request), name=body.nombre, address=body.direccion)
    record("consultorios.alta", request=request, obj=loc)
    return _location_out(loc)


@router.patch("/consultorios/{location_id}")
@requires("consultorios.editar")
def update_location(request: HttpRequest, location_id: int, body: LocationPatch) -> dict[str, Any]:
    loc = get_object_or_404(Location.objects, pk=location_id)
    loc.name = body.nombre if body.nombre is not None else loc.name
    loc.address = body.direccion if body.direccion is not None else loc.address
    loc.save()
    record("consultorios.editar", request=request, obj=loc, data=body.dict(exclude_none=True))
    return _location_out(loc)


@router.delete("/consultorios/{location_id}")
@requires("consultorios.editar")
def delete_location(request: HttpRequest, location_id: int) -> dict[str, Any]:
    loc = get_object_or_404(Location.objects, pk=location_id)
    _delete_used(loc)
    record("consultorios.baja", request=request, obj=loc)
    return {}


@router.post("/consultorios/{location_id}/salas")
@requires("consultorios.editar")
def create_room(request: HttpRequest, location_id: int, body: RoomIn) -> dict[str, Any]:
    loc = get_object_or_404(Location.objects, pk=location_id)
    room = Room.objects.create(organization=_org(request), location=loc, name=body.nombre)
    record("salas.alta", request=request, obj=room)
    return {"id": room.pk, "nombre": room.name}


@router.patch("/salas/{room_id}")
@requires("consultorios.editar")
def update_room(request: HttpRequest, room_id: int, body: RoomIn) -> dict[str, Any]:
    room = get_object_or_404(Room.objects, pk=room_id)
    room.name = body.nombre
    room.save()
    record("salas.editar", request=request, obj=room, data={"nombre": body.nombre})
    return {"id": room.pk, "nombre": room.name}


@router.delete("/salas/{room_id}")
@requires("consultorios.editar")
def delete_room(request: HttpRequest, room_id: int) -> dict[str, Any]:
    room = get_object_or_404(Room.objects, pk=room_id)
    _delete_used(room)
    record("salas.baja", request=request, obj=room)
    return {}


# --- Primer arranque ---


def check_setup_token(token: str) -> None:
    """Solo en una instalación sin organización y con el token del log (también para restaurar)."""
    if Organization.objects.exists():
        raise DeniedError(404, "no_existe", _("La instalación ya está configurada."))
    if not hmac.compare_digest(token.strip(), setup_token()):
        raise DeniedError(
            403, "token", _("El token de instalación no es correcto. Búscalo en el log del contenedor.")
        )


@setup_router.get("")
@public
def setup_status(request: HttpRequest) -> dict[str, Any]:
    return {
        "pendiente": not Organization.objects.exists(),
        "paises": installed_countries(),
        "pais_predeterminado": settings.COUNTRY,
    }


@setup_router.post("")
@public
def setup(request: HttpRequest, body: SetupIn) -> dict[str, Any]:
    check_setup_token(body.token)
    country = body.pais or settings.COUNTRY
    # En modo consultorio quien instala es quien atiende. Un país no instalado lo rechaza create_first_org.
    known = country in installed_countries()
    name, cedula = clean_identity(
        body.nombre,
        body.cedula if known else "",
        cedula_required=known and body.modo == Organization.Mode.MONO,
        country=country,
    )
    try:
        _valid(
            lambda: create_first_org(
                body.organizacion,
                body.email,
                body.llaves,
                name,
                cedula,
                mode=body.modo,
                encryption=body.cifrado,
                country=body.pais,
                require_2fa=body.requiere_2fa,
            )
        )
    except ValueError as exc:
        raise DeniedError(400, "datos", _("Opción no válida: %(campo)s.") % {"campo": exc}) from exc
    return {}
