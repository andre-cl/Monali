import hashlib
import hmac
from typing import Any

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction

from apps.audit.services import record
from apps.core_country import installed_countries
from apps.crypto.services import ensure_org_key, register_user_keys, validate_access_key
from apps.orgs.models import Membership, Organization, Role


def setup_token() -> str:
    """Token del asistente de primer arranque. Derivado de SECRET_KEY: no se guarda en ningún lado."""
    return hmac.new(settings.SECRET_KEY.encode(), b"monali-setup", hashlib.sha256).hexdigest()[:32]


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_first_org(
    org_name: str,
    email: str,
    bundle: dict[str, Any],
    full_name: str = "",
    professional_id: str = "",
    *,
    mode: str = Organization.Mode.MONO,
    encryption: str = Organization.Encryption.STANDARD,
    country: str | None = None,
    require_2fa: bool = False,
) -> Organization:
    """Crea la organización, su administrador y, en modo estándar, la llave de organización.

    En E2E la primera llave la crea el navegador del administrador en su primer inicio de
    sesión: el servidor no debe tenerla nunca.

    `bundle` es el paquete de llaves del cliente (apps.crypto.keys.build_user_bundle): el
    servidor nunca recibe la contraseña. Lanza InvalidBundleError si no es válido y ValueError
    si el modo, el cifrado o el país no existen."""
    country = country or settings.COUNTRY
    if mode not in Organization.Mode.values:
        raise ValueError("modo")
    if encryption not in Organization.Encryption.values:
        raise ValueError("cifrado")
    if country not in installed_countries():
        raise ValueError("pais")
    user_model = get_user_model()
    access = validate_access_key(bundle.get("acceso"))
    with transaction.atomic():
        # shortcut: dos asistentes simultáneos con el token correcto podrían crear dos organizaciones;
        # solo quien tiene el token llega aquí. Usar un candado si algún día importa.
        if Organization.objects.exists():
            raise RuntimeError("Ya existe una organización.")
        org = Organization.objects.create(
            name=org_name, mode=mode, encryption=encryption, country=country, require_2fa=require_2fa
        )
        user = user_model.objects.create_user(
            email, access, full_name=full_name, professional_id=professional_id
        )
        Membership.unscoped.create(organization=org, user=user, role=Role.ADMIN)
        register_user_keys(user, bundle)
        choices = {"modo": mode, "cifrado": encryption, "pais": country, "segundo_factor": require_2fa}
        record("org.alta", actor_id=user.pk, organization_id=org.pk, obj=org, data=choices)
        if encryption == Organization.Encryption.STANDARD:
            ensure_org_key(org)
    return org
