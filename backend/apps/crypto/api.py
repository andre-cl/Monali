"""Llaves para el navegador y operaciones que en modo E2E hace un cliente."""

from typing import Any

from django.contrib.auth import get_user_model
from django.db import transaction
from django.http import HttpRequest
from django.utils.translation import gettext as _
from ninja import Router, Schema

from apps.audit.services import record as audit
from apps.crypto import services, signing
from apps.crypto.envelope import CryptoError
from apps.crypto.keys import b64d, b64e
from apps.crypto.models import OrgKey, OrgKeyGrant, RecordKey, UserKeys
from apps.orgs.models import Organization
from apps.orgs.permissions import DeniedError, requires, verified

router = Router(tags=["cifrado"])


class RotationIn(Schema):
    """Llave nueva preparada por el navegador. Vacía = que rote el servidor (solo modo estándar)."""

    key_id: str | None = None
    entregas: dict[str, str] = {}  # id de usuario -> sealed box (base64url)  # noqa: RUF012
    expedientes: dict[str, str] = {}  # id de RecordKey -> copia re-cifrada (base64url)  # noqa: RUF012
    firmas: dict[str, str] = {}  # id de usuario -> firma Ed25519 de quien entrega (obligatoria en E2E)  # noqa: RUF012


class GrantIn(Schema):
    usuario: int
    sobre: str
    firma: str | None = None  # obligatoria en E2E


def _org(request: HttpRequest) -> Organization:
    org: Organization = request.membership.organization  # type: ignore[attr-defined]
    return org


def _bad(exc: Exception) -> DeniedError:
    return DeniedError(400, "llaves", _("Los sobres no son válidos (%(motivo)s).") % {"motivo": exc})


@router.get("/llaves")
@verified
def my_keys(request: HttpRequest) -> dict[str, Any]:
    """Todo lo que el navegador necesita para abrir sus llaves después del login."""
    user: Any = request.user
    user_keys = UserKeys.objects.filter(user=user).first()
    if user_keys is None:
        raise DeniedError(404, "sin_llaves", _("Este usuario aún no tiene llaves."))
    membership = request.membership  # type: ignore[attr-defined]
    org_grant = None
    if membership is not None:
        grant = OrgKeyGrant.objects.select_related("org_key").filter(user=user).first()
        if grant is not None:
            org_grant = {
                "key_id": grant.org_key.key_id,
                "sobre": b64e(bytes(grant.env)),
                "firma": b64e(bytes(grant.signature)) if grant.signature else None,
                "firmado_por": grant.signed_by_id,
                "firmante_publica": services.sign_key_of(grant.signed_by_id),
            }
    org = membership.organization if membership is not None else None
    # Entrega la privada cifrada y la llave de organización sellada: queda en la bitácora.
    audit("crypto.llaves", request=request, data={"organizacion": org_grant is not None})
    return {
        "usuario": user.pk,  # va en el mensaje firmado de cada entrega
        "publica": b64e(bytes(user_keys.public_key)),
        # Nula en cuentas anteriores a 6c: el navegador la deriva y la sube (POST /firma).
        "firma_publica": b64e(bytes(user_keys.sign_public_key)) if user_keys.sign_public_key else None,
        # Nula en cuentas anteriores: el navegador la firma y la sube (POST /firma).
        "publica_firma": _b64_or_none(user_keys.public_key_signature),
        # Para verificar entregas firmadas por el servidor (solo valen en modo estándar).
        "firma_servidor": b64e(signing.server_sign_public()),
        "cifrado": org.encryption if org is not None else None,
        "privada": b64e(bytes(user_keys.private_key_env)),
        "recuperacion": b64e(bytes(user_keys.recovery_env)),
        "kdf": {"salt": b64e(bytes(user_keys.kdf_salt)), "ops": user_keys.kdf_ops, "mem": user_keys.kdf_mem},
        "organizacion": org_grant,
    }


class SignKeyIn(Schema):
    firma_publica: str
    firma_prueba: str
    publica_firma: str | None = None  # firma de la pública X25519 (cuentas anteriores a la revisión)


def _b64_or_none(value: Any) -> str | None:
    return b64e(bytes(value)) if value else None


def _signatures(user_ids: Any) -> dict[int, tuple[str | None, str | None]]:
    """(pública de firma, firma de la pública X25519) de cada usuario, para que el navegador
    compruebe a quién sella antes de entregarle una llave."""
    rows = UserKeys.objects.filter(user_id__in=user_ids).values_list(
        "user_id", "sign_public_key", "public_key_signature"
    )
    return {user_id: (_b64_or_none(sign), _b64_or_none(binding)) for user_id, sign, binding in rows}


@router.post("/firma")
@verified
def upload_sign_key(request: HttpRequest, body: SignKeyIn) -> dict[str, str]:
    """Cuentas anteriores a la fase 6c: el navegador deriva su pública de firma y la sube una vez.
    Igual con la firma de su pública X25519 (cuentas anteriores a la revisión de las fases 1-3)."""
    user: Any = request.user
    try:
        sign_public = services.verified_sign_key(body.firma_publica, body.firma_prueba)
    except services.InvalidBundleError as exc:
        raise DeniedError(400, "firma", _("La llave de firma no es válida.")) from exc
    if body.publica_firma is not None:
        _store_public_key_signature(request, user, sign_public, body.publica_firma)
    with transaction.atomic():
        user_keys = UserKeys.objects.select_for_update().filter(user=user).first()
        if user_keys is None:
            raise DeniedError(404, "sin_llaves", _("Este usuario aún no tiene llaves."))
        if user_keys.sign_public_key and bytes(user_keys.sign_public_key) != sign_public:
            raise DeniedError(409, "firma", _("Ya tienes una llave de firma; no se reemplaza."))
        if not user_keys.sign_public_key:
            user_keys.sign_public_key = sign_public
            user_keys.save(update_fields=["sign_public_key"])
            audit("crypto.firma_alta", request=request, actor_id=user.pk)
    return {}


def _store_public_key_signature(request: HttpRequest, user: Any, sign_public: bytes, signature: str) -> None:
    with transaction.atomic():
        user_keys = UserKeys.objects.select_for_update().filter(user=user).first()
        if user_keys is None:
            raise DeniedError(404, "sin_llaves", _("Este usuario aún no tiene llaves."))
        if user_keys.public_key_signature:
            return  # ya la tiene: no se reemplaza
        try:
            user_keys.public_key_signature = services.verified_public_key_signature(
                sign_public, bytes(user_keys.public_key), signature
            )
        except services.InvalidBundleError as exc:
            raise DeniedError(400, "publica", _("La firma de tu llave pública no es válida.")) from exc
        user_keys.save(update_fields=["public_key_signature"])
        audit("crypto.publica_firmada", request=request, actor_id=user.pk)


@router.get("/publicas")
@requires("expedientes.compartir")
def public_keys(request: HttpRequest) -> list[dict[str, Any]]:
    """Llaves públicas de los miembros con rol clínico, para entregarles un expediente."""
    org = _org(request)
    entitled = services.entitled_public_keys(org)
    names = dict(get_user_model().objects.filter(pk__in=entitled).values_list("pk", "full_name"))
    signatures = _signatures(entitled)
    return [
        {
            "usuario": user_id,
            "nombre": names.get(user_id) or "",
            "publica": b64e(public),
            # Para verificar sus entregas y su pública; la huella se compara en persona (TOFU).
            "firma": sign,
            "publica_firma": binding,
            "huella": signing.fingerprint(b64d(sign)) if sign else None,
        }
        for user_id, public in sorted(entitled.items())
        for sign, binding in [signatures.get(user_id, (None, None))]
    ]


@router.get("/org")
@requires("org.editar")
def org_state(request: HttpRequest) -> dict[str, Any]:
    """Lo que un cliente necesita para rotar la llave de organización o pasar a E2E."""
    org = _org(request)
    current = OrgKey.objects.first()
    entitled = services.entitled_public_keys(org)
    signatures = _signatures(entitled)
    # Da la copia de organización de TODAS las llaves de expediente.
    audit("crypto.org_estado", request=request, obj=org)
    return {
        "organizacion": org.pk,  # el cliente arma el key_id (org:<pk>:<hex>)
        "modo": org.encryption,
        "rotacion_pendiente": org.key_rotation_pending,
        "llave_actual": current.key_id if current else None,
        # Solo roles clínicos: son exactamente las entregas que exige una rotación.
        "miembros": [
            {
                "usuario": user_id,
                "publica": b64e(public),
                "firma": signatures[user_id][0],
                "publica_firma": signatures[user_id][1],
            }
            for user_id, public in sorted(entitled.items())
        ],
        "expedientes": [
            {"id": r.pk, "key_id": r.key_id, "copia": b64e(bytes(r.org_env))}
            for r in RecordKey.objects.filter(org_env__isnull=False).order_by("id")
        ],
    }


@router.post("/org/rotar")
@requires("org.editar")
def rotate(request: HttpRequest, body: RotationIn) -> dict[str, str]:
    """Estándar: sin key_id, rota el servidor. E2E: el cliente manda la llave nueva ya entregada."""
    org = _org(request)
    try:
        standard = org.encryption == Organization.Encryption.STANDARD
        if standard and body.key_id is None:
            new = services.rotate_org_key(org, request)
        elif standard:
            # Sin copia para el servidor, la organización quedaría a medias entre los dos modos.
            raise DeniedError(
                400, "llaves", _("En modo estándar la rotación la hace el servidor; no mandes llave.")
            )
        elif body.key_id is None:
            raise DeniedError(400, "llaves", _("En modo E2E la rotación la prepara tu navegador."))
        else:
            services.require_signatures(org, body.entregas, body.firmas)
            new = services.apply_rotation(
                org,
                key_id=body.key_id,
                grants=body.entregas,
                record_rewraps=body.expedientes,
                server_env=None,
                request=request,
                signatures=body.firmas,
                signer_id=request.user.pk,
            )
    except (services.InvalidKeyMaterialError, CryptoError) as exc:
        raise _bad(exc) from exc
    return {"key_id": new.key_id}


@router.post("/org/e2e")
@requires("org.editar")
def switch_to_e2e(request: HttpRequest, body: RotationIn) -> dict[str, str]:
    try:
        if set(body.entregas) - set(body.firmas):  # pasar a E2E: toda entrega la firma una persona
            raise services.InvalidKeyMaterialError("firma")
        services.switch_to_e2e(
            _org(request),
            key_id=body.key_id or "",
            grants=body.entregas,
            record_rewraps=body.expedientes,
            request=request,
            signatures=body.firmas,
            signer_id=request.user.pk,
        )
    except services.InvalidKeyMaterialError as exc:
        raise _bad(exc) from exc
    return {"modo": Organization.Encryption.E2E}


@router.post("/org/entrega")
@requires("org.editar")
def grant(request: HttpRequest, body: GrantIn) -> dict[str, str]:
    """E2E: el navegador de un administrador entrega la llave de organización a un miembro nuevo."""
    try:
        org = _org(request)
        services.require_signatures(
            org, {body.usuario: body.sobre}, {body.usuario: body.firma} if body.firma else {}
        )
        services.store_client_org_grant(
            org,
            body.usuario,
            b64d(body.sobre),
            request,
            signature=b64d(body.firma) if body.firma else None,
            signer_id=request.user.pk,
        )
    except (CryptoError, services.InvalidKeyMaterialError) as exc:
        raise _bad(exc) from exc
    return {}
