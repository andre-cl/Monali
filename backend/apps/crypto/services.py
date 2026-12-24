"""Operaciones sobre la jerarquía de llaves.

Modo estándar: el servidor puede abrir la llave de organización (copia con la llave
maestra) y hace él mismo entregas, llaves de expediente y rotaciones.
Modo E2E: el servidor no tiene esa copia. Solo guarda lo que el cliente ya cifró, después
de validar que esté completo y con los key_id correctos.
"""

import hashlib
import re
import secrets
import uuid
from collections.abc import Iterable, Mapping
from typing import Any

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.http import HttpRequest
from django.utils import timezone

from apps.audit.services import record as audit
from apps.crypto import envelope as env
from apps.crypto import keys, signing
from apps.crypto.envelope import CryptoError
from apps.crypto.keys import record_context, record_key_id
from apps.crypto.master import decrypt_server, encrypt_server, server_key_id
from apps.crypto.models import ImportedSigner, OrgKey, OrgKeyGrant, RecordKey, RecordKeyGrant, UserKeys
from apps.orgs.models import Membership, Organization
from apps.orgs.permissions import MATRIX

E2E = Organization.Encryption.E2E
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
# Roles que reciben la llave de organización y llaves de expediente (la recepcionista no).
CLINICAL_ROLES = MATRIX["clinica.llaves"]
# Topes para parámetros de Argon2id enviados por el cliente: más que esto colgaría el navegador.
_MAX_OPS, _MAX_MEM = 10, 1024**3


class InvalidBundleError(ValueError):
    """El paquete de llaves de un usuario no tiene el formato esperado."""


class InvalidKeyMaterialError(ValueError):
    """Sobres de un cliente incompletos o cifrados para otra llave."""


# --- Identificadores y contextos (el cliente los calcula igual) ---


def new_org_key_id(org: Organization) -> str:
    return f"org:{org.pk}:{secrets.token_hex(6)}"


def _valid_org_key_id(org: Organization, key_id: str) -> bool:
    return re.fullmatch(rf"org:{org.pk}:[0-9a-f]{{12}}", key_id) is not None


def _org_context(key_id: str) -> str:
    return f"org-key:{key_id}"


# --- Llaves del usuario ---


def _b64(value: Any, size: int | None = None) -> bytes:
    if not isinstance(value, str):
        raise InvalidBundleError("formato")
    try:
        data = keys.b64d(value)
    except CryptoError as exc:
        raise InvalidBundleError("formato") from exc
    if size is not None and len(data) != size:
        raise InvalidBundleError("tamaño")
    return data


def _aead_env(value: Any, key_id: str) -> bytes:
    data = _b64(value)
    try:
        parsed = env.parse(data)
    except CryptoError as exc:
        raise InvalidBundleError(exc.code) from exc
    if parsed.alg != env.ALG_AEAD or parsed.key_id != key_id:
        raise InvalidBundleError("sobre")
    return data


def validate_access_key(value: Any) -> str:
    if not isinstance(value, str) or not _HEX64.match(value):
        raise InvalidBundleError("acceso")
    return value


def _kdf_values(kdf: Any) -> dict[str, Any]:
    """Sal y parámetros de Argon2id del cliente; nunca por debajo de los mínimos del servidor."""
    try:
        ops, mem, salt = kdf["ops"], kdf["mem"], _b64(kdf["salt"], keys.SALT_BYTES)
    except (KeyError, TypeError) as exc:
        raise InvalidBundleError("incompleto") from exc
    if not (isinstance(ops, int) and isinstance(mem, int)):
        raise InvalidBundleError("kdf")
    if not (settings.KDF_OPSLIMIT <= ops <= _MAX_OPS and settings.KDF_MEMLIMIT <= mem <= _MAX_MEM):
        raise InvalidBundleError("kdf")
    return {"kdf_salt": salt, "kdf_ops": ops, "kdf_mem": mem}


def rewrap_private_key(user: Any, bundle: Mapping[str, Any]) -> str:
    """Cambio de contraseña (ASVS B-01): la MISMA privada envuelta con la llave de la contraseña
    nueva. El par de llaves, la firma y el kit de recuperación no cambian.

    Devuelve la llave de acceso nueva, ya validada, para `set_password`."""
    try:
        values = {**_kdf_values(bundle["kdf"]), "private_key_env": _aead_env(bundle["privada"], "wrap")}
        access = validate_access_key(bundle["acceso"])
    except (KeyError, TypeError) as exc:
        raise InvalidBundleError("incompleto") from exc
    if not UserKeys.objects.filter(user=user).update(**values, updated_at=timezone.now()):
        raise InvalidBundleError("sin_llaves")
    return access


def register_user_keys(user: Any, bundle: Mapping[str, Any]) -> UserKeys:
    """Valida y guarda el paquete que generó el cliente (crea o reemplaza)."""
    try:
        values = {
            **_kdf_values(bundle["kdf"]),
            "public_key": _b64(bundle["publica"], 32),
            "private_key_env": _aead_env(bundle["privada"], "wrap"),
            "recovery_env": _aead_env(bundle["recuperacion"], "recovery"),
        }
        verifier = bundle["verificador_recuperacion"]
        validate_access_key(bundle["acceso"])
        values["sign_public_key"] = verified_sign_key(bundle["firma_publica"], bundle["firma_prueba"])
    except (KeyError, TypeError) as exc:
        raise InvalidBundleError("incompleto") from exc
    if not isinstance(verifier, str) or not _HEX64.match(verifier):
        raise InvalidBundleError("verificador")
    previous = UserKeys.objects.filter(user=user).values_list("sign_public_key", flat=True).first()
    if previous and bytes(previous) != values["sign_public_key"]:
        raise InvalidBundleError("firma")  # recuperar conserva el par de llaves, y con él la firma
    values["public_key_signature"] = verified_public_key_signature(
        values["sign_public_key"], values["public_key"], bundle.get("publica_firma")
    )
    values["recovery_verifier_hash"] = hashlib.sha256(bytes.fromhex(verifier)).hexdigest()
    values["updated_at"] = timezone.now()
    user_keys, _created = UserKeys.objects.update_or_create(user=user, defaults=values)
    return user_keys


def verified_sign_key(sign_public_b64: Any, proof_b64: Any) -> bytes:
    """La pública de firma, solo si viene con la prueba de que el cliente tiene la privada."""
    try:
        sign_public, proof = keys.b64d(str(sign_public_b64)), keys.b64d(str(proof_b64))
    except CryptoError as exc:
        raise InvalidBundleError("firma") from exc
    if len(sign_public) != 32 or not signing.verify(
        sign_public, signing.possession_message(sign_public), proof
    ):
        raise InvalidBundleError("firma")
    return sign_public


def verified_public_key_signature(sign_public: bytes, public_key: bytes, signature_b64: Any) -> bytes:
    """La firma de la pública X25519, solo si la hizo la llave de firma de la misma persona."""
    try:
        signature = keys.b64d(str(signature_b64))
    except CryptoError as exc:
        raise InvalidBundleError("publica") from exc
    if not signing.verify(sign_public, signing.public_key_message(public_key), signature):
        raise InvalidBundleError("publica")
    return signature


def recovery_matches(user_keys: UserKeys, verifier: str) -> bool:
    if not _HEX64.match(verifier):
        return False
    digest = hashlib.sha256(bytes.fromhex(verifier)).hexdigest()
    return secrets.compare_digest(digest, user_keys.recovery_verifier_hash)


def entitled_public_keys(org: Organization) -> dict[int, bytes]:
    """Llave pública de cada miembro con rol clínico que ya tiene paquete de llaves.

    Es exactamente a quiénes debe entregarse la llave de organización en una rotación."""
    rows = UserKeys.objects.filter(
        user__memberships__organization=org, user__memberships__role__in=CLINICAL_ROLES
    ).values_list("user_id", "public_key")
    return {user_id: bytes(public) for user_id, public in rows}


def _entitled(org: Organization, user_ids: Iterable[int]) -> bool:
    ids = set(user_ids)
    allowed = Membership.unscoped.filter(organization=org, user_id__in=ids, role__in=CLINICAL_ROLES)
    return set(allowed.values_list("user_id", flat=True)) == ids


def lock_org(org: Organization) -> Organization:
    """Candado de la organización para quien escribe con una llave de expediente (ver _lock)."""
    return _lock(org)


def _lock(org: Organization) -> Organization:
    """Candado sobre la organización: una sola operación de llaves a la vez (rotar, entregar,
    crear llaves de expediente). Devuelve la fila recién leída."""
    return Organization.objects.select_for_update().get(pk=org.pk)


# --- Llave de organización ---


def _current(org: Organization) -> OrgKey | None:
    return OrgKey.unscoped.filter(organization=org).first()


def _server_key(org: Organization) -> tuple[OrgKey, bytes]:
    """Fila vigente y llave de organización en claro, leídas juntas (solo modo estándar)."""
    current = _current(org)
    if org.encryption == E2E or current is None or current.server_env is None:
        raise CryptoError("modo_e2e")
    return current, decrypt_server(bytes(current.server_env), _org_context(current.key_id))


def org_key_for_server(org: Organization) -> bytes:
    """La llave de organización en claro, solo posible en modo estándar."""
    return _server_key(org)[1]


def ensure_org_key(org: Organization, request: HttpRequest | None = None) -> OrgKey:
    """Crea la llave de organización (modo estándar) y la entrega a los miembros con rol clínico."""
    with transaction.atomic():
        org = _lock(org)
        existing = _current(org)
        if existing is not None:
            return existing
        if org.encryption == E2E:
            raise CryptoError("modo_e2e")
        key, key_id = keys.random_key(), new_org_key_id(org)
        created: OrgKey = OrgKey.unscoped.create(
            organization=org, key_id=key_id, server_env=encrypt_server(key, _org_context(key_id))
        )
        sealed = {
            user_id: env.seal(public, key_id, key) for user_id, public in entitled_public_keys(org).items()
        }
        OrgKeyGrant.unscoped.bulk_create(
            OrgKeyGrant(
                organization=org,
                org_key=created,
                user_id=user_id,
                env=data,
                **_signed(org, key_id, user_id, data, None, None),
            )
            for user_id, data in sealed.items()
        )
        audit("crypto.org_llave_alta", request=request, organization_id=org.pk, data={"key_id": key_id})
    return created


def grant_org_key(org: Organization, user: Any, request: HttpRequest | None = None) -> None:
    """Entrega la llave de organización a un miembro con rol clínico (modo estándar).

    Sin llaves o sin rol clínico (recepcionista) no hace nada. En E2E lo hace un cliente."""
    user_keys = UserKeys.objects.filter(user=user).first()
    if user_keys is None or not _entitled(org, [user.pk]):
        return
    ensure_org_key(org, request)
    with transaction.atomic():
        org = _lock(org)
        current, key = _server_key(org)
        sealed = env.seal(bytes(user_keys.public_key), current.key_id, key)
        OrgKeyGrant.unscoped.update_or_create(
            org_key=current,
            user=user,
            defaults={
                "organization": org,
                "env": sealed,
                **_signed(org, current.key_id, user.pk, sealed, None, None),
            },
        )
        audit("crypto.org_entrega", request=request, organization_id=org.pk, data={"usuario": user.pk})


def store_client_org_grant(
    org: Organization,
    user_id: int,
    data: bytes,
    request: HttpRequest | None = None,
    *,
    signature: bytes | None = None,
    signer_id: int | None = None,
) -> None:
    """E2E: guarda la entrega que preparó el navegador de un administrador para un miembro."""
    with transaction.atomic():
        org = _lock(org)
        current = _current(org)
        if current is None or not _entitled(org, [user_id]):
            raise InvalidKeyMaterialError("miembro")
        _check(data, env.ALG_SEALED, current.key_id)
        signed = _signed(org, current.key_id, user_id, data, signature, signer_id)
        OrgKeyGrant.unscoped.update_or_create(
            org_key=current, user_id=user_id, defaults={"organization": org, "env": data, **signed}
        )
        audit("crypto.org_entrega", request=request, organization_id=org.pk, data={"usuario": user_id})


def _normalize(envelopes: Mapping[Any, Any]) -> dict[int, bytes]:
    out = {}
    for key, value in envelopes.items():
        try:
            out[int(key)] = keys.b64d(value) if isinstance(value, str) else bytes(value)
        except (CryptoError, ValueError, TypeError) as exc:
            raise InvalidKeyMaterialError("formato") from exc
    return out


def _check(data: bytes, alg: int, key_id: str) -> None:
    try:
        parsed = env.parse(data)
    except CryptoError as exc:
        raise InvalidKeyMaterialError(exc.code) from exc
    if parsed.alg != alg or parsed.key_id != key_id:
        raise InvalidKeyMaterialError("sobre")


def _signed(
    org: Organization, key_id: str, user_id: int, data: bytes, signature: bytes | None, signer_id: int | None
) -> dict[str, Any]:
    """Campos de firma de una entrega.

    - Con firma del cliente: se verifica con la pública de firma de quien entrega.
    - Sin firma, modo estándar: la firma el servidor con su llave (derivada de la maestra).
    - Sin firma, E2E: queda sin firma. La API exige firma en E2E y el navegador rechaza las
      entregas E2E que no firmó una persona: el servidor no puede presentarse como un miembro.
    """
    if signature is not None:
        found = None
        if signer_id is not None:
            found = (
                UserKeys.objects.filter(user_id=signer_id).values_list("sign_public_key", flat=True).first()
            )
        message = signing.grant_message(key_id, user_id, data)
        if not found or not signing.verify(bytes(found), message, signature):
            raise InvalidKeyMaterialError("firma")
        return {"signature": signature, "signed_by_id": signer_id}
    if org.encryption == E2E:
        return {"signature": None, "signed_by_id": None}
    return {
        "signature": signing.server_sign(signing.grant_message(key_id, user_id, data)),
        "signed_by_id": None,
    }


def sign_key_of(user_id: int | None) -> str | None:
    """Pública de firma (base64url) de quien firmó una entrega; el navegador la fija (TOFU)."""
    if user_id is None:
        return None
    found = UserKeys.objects.filter(user_id=user_id).values_list("sign_public_key", flat=True).first()
    if not found:  # autor de otra instancia (fase 12c): su pública vino en el paquete
        found = (
            ImportedSigner.objects.filter(user_id=user_id).values_list("sign_public_key", flat=True).first()
        )
    return keys.b64e(bytes(found)) if found else None


def require_signatures(
    org: Organization, grants: Mapping[Any, Any], signatures: Mapping[Any, Any] | None
) -> None:
    """En E2E toda entrega que manda un cliente viene firmada por él."""
    if org.encryption == E2E and set(_normalize(grants)) - set(_normalize(signatures or {})):
        raise InvalidKeyMaterialError("firma")


def apply_rotation(
    org: Organization,
    *,
    key_id: str,
    grants: Mapping[Any, Any],
    record_rewraps: Mapping[Any, Any],
    server_env: bytes | None,
    request: HttpRequest | None = None,
    signatures: Mapping[Any, Any] | None = None,
    signer_id: int | None = None,
) -> OrgKey:
    """Reemplaza la llave de organización. Exige entregas para todos los miembros con rol
    clínico y la copia re-cifrada de todas las llaves de expediente con copia de organización.

    Todo se valida dentro de la transacción y con el candado puesto: si alguien entra o se crea
    un expediente mientras tanto, la rotación se rechaza en vez de dejar algo sin re-cifrar."""
    grant_envs, rewrap_envs = _normalize(grants), _normalize(record_rewraps)
    grant_sigs = _normalize(signatures or {})
    if not _valid_org_key_id(org, key_id):
        raise InvalidKeyMaterialError("key_id")
    for data in grant_envs.values():
        _check(data, env.ALG_SEALED, key_id)
    for data in rewrap_envs.values():
        _check(data, env.ALG_AEAD, key_id)
    if server_env is not None:
        _check(server_env, env.ALG_AEAD, server_key_id())
    with transaction.atomic():
        org = _lock(org)
        current = _current(org)
        if current is not None and current.key_id == key_id:
            raise InvalidKeyMaterialError("key_id")
        if set(grant_envs) != set(entitled_public_keys(org)):
            raise InvalidKeyMaterialError("entregas")
        records = {r.pk: r for r in RecordKey.unscoped.filter(organization=org, org_env__isnull=False)}
        if set(rewrap_envs) != set(records):
            raise InvalidKeyMaterialError("expedientes")
        OrgKey.unscoped.filter(organization=org).delete()  # borra también sus entregas
        new: OrgKey = OrgKey.unscoped.create(organization=org, key_id=key_id, server_env=server_env)
        OrgKeyGrant.unscoped.bulk_create(
            OrgKeyGrant(
                organization=org,
                org_key=new,
                user_id=user_id,
                env=data,
                **_signed(org, key_id, user_id, data, grant_sigs.get(user_id), signer_id),
            )
            for user_id, data in grant_envs.items()
        )
        for pk, data in rewrap_envs.items():
            records[pk].org_env = data
        RecordKey.unscoped.bulk_update(records.values(), ["org_env"])
        Organization.objects.filter(pk=org.pk).update(key_rotation_pending=False)
        audit("crypto.org_rotacion", request=request, organization_id=org.pk, data={"key_id": key_id})
    return new


def rotate_org_key(org: Organization, request: HttpRequest | None = None) -> OrgKey:
    """Rotación hecha por el servidor (solo modo estándar)."""
    with transaction.atomic():
        org = _lock(org)
        old = org_key_for_server(org)
        new, key_id = keys.random_key(), new_org_key_id(org)
        rewraps = {}
        for record in RecordKey.unscoped.filter(organization=org, org_env__isnull=False):
            context = record_context(record.key_id)
            rewraps[record.pk] = env.encrypt(
                new, key_id, env.decrypt(old, bytes(record.org_env), context), context
            )
        grants = {
            user_id: env.seal(public, key_id, new) for user_id, public in entitled_public_keys(org).items()
        }
        return apply_rotation(
            org,
            key_id=key_id,
            grants=grants,
            record_rewraps=rewraps,
            server_env=encrypt_server(new, _org_context(key_id)),
            request=request,
        )


def switch_to_e2e(
    org: Organization,
    *,
    key_id: str,
    grants: Mapping[Any, Any],
    record_rewraps: Mapping[Any, Any],
    request: HttpRequest | None = None,
    signatures: Mapping[Any, Any] | None = None,
    signer_id: int | None = None,
) -> None:
    """Pasa a E2E con una llave nueva generada por el cliente y sin copia en el servidor.
    Rotar es obligatorio: quien tuvo la llave maestra pudo guardar la llave anterior."""
    with transaction.atomic():
        org = _lock(org)
        if org.encryption == E2E:
            raise InvalidKeyMaterialError("ya_e2e")
        apply_rotation(
            org,
            key_id=key_id,
            grants=grants,
            record_rewraps=record_rewraps,
            server_env=None,
            signatures=signatures,
            signer_id=signer_id,
        )
        Organization.objects.filter(pk=org.pk).update(encryption=E2E)
        org.encryption = E2E
        # El servidor tuvo la llave maestra, así que pudo abrir toda copia de organización.
        for latest in _latest_versions(org):
            if latest.org_env is not None:
                _rekey(org, latest, request)
        audit("crypto.modo_e2e", request=request, organization_id=org.pk, data={"key_id": key_id})


def revoke_org_access(org: Organization, user: Any, request: HttpRequest | None = None) -> None:
    """Quien sale de la organización o deja de tener rol clínico: borra sus entregas y rota
    (estándar) o marca la rotación pendiente (E2E).

    Se llama después de borrar la membresía o de cambiar el rol: la rotación entrega la llave
    nueva solo a quienes siguen teniendo derecho.
    """
    if _entitled(org, [user.pk]):
        raise ValueError("Sigue siendo miembro con rol clínico: borra la membresía o cambia el rol primero.")
    with transaction.atomic():
        org = _lock(org)
        had_grants = set(
            RecordKeyGrant.unscoped.filter(organization=org, user=user).values_list(
                "record_key__record_uid", flat=True
            )
        )
        OrgKeyGrant.unscoped.filter(organization=org, user=user).delete()
        RecordKeyGrant.unscoped.filter(organization=org, user=user).delete()
        audit("crypto.acceso_revocado", request=request, organization_id=org.pk, data={"usuario": user.pk})
        if _current(org) is None:
            return
        if org.encryption == E2E:
            Organization.objects.filter(pk=org.pk).update(key_rotation_pending=True)
        else:
            rotate_org_key(org, request)
        # Tuvo la llave de organización (abre toda copia de organización) y sus entregas directas.
        for latest in _latest_versions(org):
            if latest.org_env is not None or latest.record_uid in had_grants:
                _rekey(org, latest, request)


def revoke_unentitled_keys(**_kwargs: Any) -> None:
    """Quita entregas a quien ya no tiene rol clínico (p. ej. el auditor desde la revisión de
    las fases 1-3). Corre tras cada `migrate`, con el esquema ya completo; normalmente no hay nada."""
    grants = list(OrgKeyGrant.unscoped.values_list("organization_id", "user_id")) + list(
        RecordKeyGrant.unscoped.values_list("organization_id", "user_id")
    )
    for org_id, user_id in sorted(set(grants)):
        org = Organization.objects.get(pk=org_id)
        if not _entitled(org, [user_id]):
            revoke_org_access(org, get_user_model().objects.get(pk=user_id))  # o ya no es miembro


# --- Llaves de expediente ---


def latest_record_key(record_uid: uuid.UUID) -> RecordKey | None:
    """La versión vigente de la llave de un expediente: con ella se escribe todo lo nuevo."""
    latest: RecordKey | None = RecordKey.unscoped.filter(record_uid=record_uid).order_by("-version").first()
    return latest


def _latest_versions(org: Organization) -> list[RecordKey]:
    latest: dict[uuid.UUID, RecordKey] = {}
    for record in RecordKey.unscoped.filter(organization=org).order_by("version"):
        latest[record.record_uid] = record
    return list(latest.values())


def _rekey(org: Organization, latest: RecordKey, request: HttpRequest | None) -> RecordKey | None:
    """Versión nueva de la llave de un expediente para quienes conservan su entrega.

    Solo la hace el servidor si puede (modo estándar y con copia de organización); si no,
    marca rotation_needed y un cliente sube la versión siguiente."""
    if org.encryption == E2E or latest.org_env is None:
        RecordKey.unscoped.filter(pk=latest.pk).update(rotation_needed=True)
        latest.rotation_needed = True
        return None
    remaining = list(RecordKeyGrant.unscoped.filter(record_key=latest).values_list("user", flat=True))
    current, org_key = _server_key(org)
    version = latest.version + 1
    key_id = record_key_id(latest.record_uid, version)
    key = keys.random_key()
    org_env = env.encrypt(org_key, current.key_id, key, record_context(key_id))
    return _save_record(
        org, latest.record_uid, version, org_env, _sealed_for(remaining, key_id, key), request
    )


def _sealed_for(user_ids: Iterable[Any], key_id: str, key: bytes) -> dict[int, bytes]:
    public = {uk.user_id: bytes(uk.public_key) for uk in UserKeys.objects.filter(user__in=list(user_ids))}
    return {user_id: env.seal(pk, key_id, key) for user_id, pk in public.items()}


def _save_record(
    org: Organization,
    record_uid: uuid.UUID,
    version: int,
    org_env: bytes | None,
    grants: Mapping[int, bytes],
    request: HttpRequest | None,
    signatures: Mapping[int, bytes] | None = None,
    signer_id: int | None = None,
) -> RecordKey:
    key_id = record_key_id(record_uid, version)
    with transaction.atomic():
        record: RecordKey = RecordKey.unscoped.create(
            organization=org,
            record_uid=record_uid,
            version=version,
            key_id=record_key_id(record_uid, version),
            org_env=org_env,
        )
        RecordKeyGrant.unscoped.bulk_create(
            RecordKeyGrant(
                organization=org,
                record_key=record,
                user_id=user_id,
                env=data,
                **_signed(org, key_id, user_id, data, (signatures or {}).get(user_id), signer_id),
            )
            for user_id, data in grants.items()
        )
        audit(
            "crypto.expediente_llave_alta",
            request=request,
            organization_id=org.pk,
            obj=record,
            data={"version": version, "usuarios": sorted(grants)},
        )
    return record


def store_client_record_key(
    org: Organization,
    *,
    record_uid: uuid.UUID,
    org_env: bytes | None,
    grants: Mapping[Any, Any],
    version: int = 1,
    request: HttpRequest | None = None,
    signatures: Mapping[Any, Any] | None = None,
    signer_id: int | None = None,
) -> RecordKey:
    """Guarda una llave de expediente que cifró el cliente (E2E, o estándar desde el navegador)."""
    key_id = record_key_id(record_uid, version)
    grant_envs = _normalize(grants)
    for data in grant_envs.values():
        _check(data, env.ALG_SEALED, key_id)
    with transaction.atomic():
        org = _lock(org)
        if org.key_rotation_pending:
            raise CryptoError("rotacion_pendiente")
        current = _current(org)
        if org_env is not None:
            _check(org_env, env.ALG_AEAD, current.key_id if current else "")
        if not _entitled(org, grant_envs):
            raise InvalidKeyMaterialError("usuarios")
        latest = latest_record_key(record_uid)
        if version != (latest.version + 1 if latest else 1):
            raise InvalidKeyMaterialError("version")
        return _save_record(
            org, record_uid, version, org_env, grant_envs, request, _normalize(signatures or {}), signer_id
        )


def store_client_record_grant(
    record: RecordKey,
    user_id: int,
    data: bytes,
    request: HttpRequest | None = None,
    *,
    signature: bytes | None = None,
    signer_id: int | None = None,
) -> None:
    """Entrega hecha por el cliente (interconsulta): la llave vigente para otro usuario clínico.
    Solo agrega: una entrega existente no se reemplaza (no se puede saber qué trae adentro)."""
    with transaction.atomic():
        org = _lock(record.organization)
        if not _entitled(org, [user_id]):
            raise InvalidKeyMaterialError("rol")
        _check(data, env.ALG_SEALED, record.key_id)
        if RecordKeyGrant.unscoped.filter(record_key=record, user_id=user_id).exists():
            raise InvalidKeyMaterialError("existe")
        signed = _signed(org, record.key_id, user_id, data, signature, signer_id)
        RecordKeyGrant.unscoped.create(
            organization=org, record_key=record, user_id=user_id, env=data, **signed
        )
        audit(
            "crypto.expediente_entrega",
            request=request,
            obj=record,
            organization_id=org.pk,
            data={"usuario": user_id},
        )


def revoke_record(record: RecordKey, user: Any, request: HttpRequest | None = None) -> RecordKey | None:
    """Quita el acceso de `user` a todas las versiones del expediente y crea la versión
    siguiente para el contenido futuro (servidor si puede; si no, queda rotation_needed)."""
    with transaction.atomic():
        org = _lock(record.organization)
        versions = RecordKey.unscoped.filter(organization=org, record_uid=record.record_uid)
        RecordKeyGrant.unscoped.filter(record_key__in=versions, user=user).delete()
        audit("crypto.expediente_revocado", request=request, obj=record, data={"usuario": user.pk})
        latest = versions.order_by("-version").first() or record  # `record` es una de las versiones
        return _rekey(org, latest, request)
