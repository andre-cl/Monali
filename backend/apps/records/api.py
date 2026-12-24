"""Expedientes (capa B). La API solo recibe y entrega sobres que cifró el cliente.

Acceso = rol clínico (matriz) + entrega de la versión vigente de la llave del expediente.
Si falta cualquiera de las dos, o si algún paciente está bloqueado por ARCO, el expediente
"no existe" (404) y el intento queda en la bitácora.

Compartir, quitar acceso y rotar: solo el terapeuta responsable o un administrador.
"""

import uuid
from collections.abc import Sequence
from typing import Any, Literal

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.db.models import Count, Exists, OuterRef, Q, QuerySet, Subquery
from django.http import FileResponse, Http404, HttpRequest
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.translation import gettext as _
from ninja import File, Form, Router, Schema
from ninja.files import UploadedFile

from apps.audit.services import record as audit
from apps.country_mx.models import CieCode
from apps.crypto import envelope as env
from apps.crypto import services, signing
from apps.crypto.envelope import CryptoError
from apps.crypto.keys import b64d, b64e
from apps.crypto.models import RecordKey, RecordKeyGrant, UserKeys
from apps.orgs.models import Membership, Organization, Role
from apps.orgs.permissions import DeniedError, can, requires
from apps.patients.models import Patient
from apps.patients.services import full_name
from apps.records.models import (
    Attachment,
    Consent,
    Note,
    NoteAddendum,
    Record,
    RecordEntry,
    RecordPatient,
    Section,
    ShareNotice,
)
from apps.records.storage import storage

router = Router(tags=["expedientes"])
catalog_router = Router(tags=["catálogos"])

# Lo que agrega un sobre al texto: cabecera con un key_id de hasta 100 caracteres, nonce y etiqueta.
ENVELOPE_OVERHEAD = 3 + 100 + 24 + 16


class RecordIn(Schema):
    pacientes: list[int]
    record_uid: uuid.UUID
    copia_org: str | None = None  # obligatoria si la política es "clinic", prohibida si es "therapist"
    entregas: dict[str, str]  # id de usuario -> sealed box con la llave del expediente
    firmas: dict[str, str] = {}  # id de usuario -> firma de la entrega (obligatoria en E2E)  # noqa: RUF012


class KeyIn(Schema):
    copia_org: str | None = None
    entregas: dict[str, str]
    firmas: dict[str, str] = {}  # noqa: RUF012


class SectionIn(Schema):
    version: int
    sobre: str


class GrantIn(Schema):
    usuario: int
    sobre: str
    firma: str | None = None  # obligatoria en E2E


class OwnerIn(Schema):
    usuario: int
    sobre: str | None = None  # entrega para el nuevo responsable, si aún no tiene
    firma: str | None = None


def _org(request: HttpRequest) -> Organization:
    org: Organization = request.membership.organization  # type: ignore[attr-defined]
    return org


def _bad(exc: Exception) -> DeniedError:
    return DeniedError(400, "llaves", _("Los sobres no son válidos (%(motivo)s).") % {"motivo": exc})


def _decode(data: str) -> bytes:
    try:
        return b64d(data)
    except CryptoError as exc:
        raise _bad(exc) from exc


def _check_policy(org: Organization, org_copy: str | None) -> None:
    if org.patient_ownership == Organization.Ownership.CLINIC and org_copy is None:
        raise DeniedError(
            400, "llaves", _("Los pacientes pertenecen a la clínica: falta la copia de organización.")
        )
    if org.patient_ownership == Organization.Ownership.THERAPIST and org_copy is not None:
        raise DeniedError(
            400, "llaves", _("Los pacientes pertenecen al terapeuta: no mandes copia de organización.")
        )


def _store_key(request: HttpRequest, uid: uuid.UUID, body: KeyIn | RecordIn, version: int) -> RecordKey:
    org = _org(request)
    _check_policy(org, body.copia_org)
    if str(request.user.pk) not in body.entregas:
        raise DeniedError(400, "llaves", _("Incluye tu propia entrega de la llave."))
    org_env = _decode(body.copia_org) if body.copia_org else None
    try:
        services.require_signatures(org, body.entregas, body.firmas)
        return services.store_client_record_key(
            org,
            record_uid=uid,
            org_env=org_env,
            grants=body.entregas,
            version=version,
            request=request,
            signatures=body.firmas,
            signer_id=request.user.pk,
        )
    except services.InvalidKeyMaterialError as exc:
        raise _bad(exc) from exc
    except CryptoError as exc:  # rotacion_pendiente de la organización
        raise DeniedError(409, exc.code, _("Primero hay que rotar la llave de la organización.")) from exc


def _client_grant(
    request: HttpRequest, latest: RecordKey, user_id: int, sobre: str, firma: str | None
) -> None:
    """Entrega hecha en el navegador de quien la manda: firmada por esa persona (en E2E, obligatorio)."""
    services.require_signatures(latest.organization, {user_id: sobre}, {user_id: firma} if firma else {})
    services.store_client_record_grant(
        latest,
        user_id,
        _decode(sobre),
        request,
        signature=_decode(firma) if firma else None,
        signer_id=request.user.pk,
    )


def _hidden(record: Record) -> bool:
    """Un paciente del expediente ejerció ARCO (bloqueado o ya suprimido)."""
    blocked = Patient.with_blocked.filter(record_links__record=record, blocked_at__isnull=False).exists()
    return record.blocked_at is not None or blocked


def _record(request: HttpRequest, uid: uuid.UUID) -> Record:
    record: Record | None = Record.objects.filter(uid=uid).first()
    if record is None or _hidden(record):
        audit("expedientes.acceso_denegado", request=request, data={"expediente": str(uid)})
        raise Http404
    return record


def _access(request: HttpRequest, uid: uuid.UUID) -> tuple[Record, RecordKey]:
    """El expediente y su llave vigente, si la persona tiene entrega de esa versión."""
    record = _record(request, uid)
    latest = services.latest_record_key(uid)
    if (
        latest is None
        or not RecordKeyGrant.objects.filter(record_key=latest, user_id=request.user.pk).exists()
    ):
        audit("expedientes.acceso_denegado", request=request, data={"expediente": str(uid)})
        raise Http404
    return record, latest


def _manage(request: HttpRequest, record: Record) -> None:
    is_admin = request.membership.role == Role.ADMIN  # type: ignore[attr-defined]
    if record.owner_id != request.user.pk and not is_admin:
        raise DeniedError(403, "responsable", _("Solo el terapeuta responsable o un administrador."))


def _writable_latest(record: Record, key_id: str) -> RecordKey:
    """Dentro de la transacción y con el candado de la organización: la versión vigente,
    otra vez leída. Así una revocación simultánea no deja escribir con la llave revocada."""
    services.lock_org(record.organization)
    latest = services.latest_record_key(record.uid)
    if latest is None or latest.rotation_needed:
        raise DeniedError(
            409,
            "rotacion_pendiente",
            _("Alguien que ya no debe leer tuvo esta llave: sube la versión nueva."),
        )
    if key_id != latest.key_id:
        raise DeniedError(409, "llave_vieja", _("La llave del expediente cambió; vuelve a cargarlo."))
    return latest


def _envelope_key_id(data: bytes) -> str:
    try:
        parsed = env.parse(data)
    except CryptoError as exc:
        raise _bad(exc) from exc
    if parsed.alg != env.ALG_AEAD:
        raise _bad(ValueError("algoritmo"))
    return parsed.key_id


def _summary(record: Record, latest: RecordKey) -> dict[str, Any]:
    return {
        "uid": record.uid,
        "responsable": record.owner_id,
        # Casos compartidos (12g): el supervisor no ve miembros ni pacientes; así sabe de quién es.
        "responsable_nombre": record.owner.full_name,
        "pacientes": list(record.links.values_list("patient_id", flat=True)),
        "version_llave": latest.version,
        "rotacion_pendiente": latest.rotation_needed,
        "creado": record.created_at,
    }


def _audit_blocked(request: HttpRequest, patient_ids: list[int]) -> None:
    for patient in Patient.with_blocked.filter(pk__in=patient_ids, blocked_at__isnull=False):
        audit("pacientes.acceso_bloqueado", request=request, obj=patient)


@router.post("")
@requires("expedientes.editar")
def create_record(request: HttpRequest, body: RecordIn) -> dict[str, Any]:
    """Expediente nuevo (individual o compartido) con la llave que generó el cliente.
    Quien lo crea queda como terapeuta responsable."""
    patients = list(Patient.objects.filter(pk__in=body.pacientes))
    if not body.pacientes or len(patients) != len(set(body.pacientes)):
        _audit_blocked(request, body.pacientes)
        raise DeniedError(400, "pacientes", _("Indica pacientes existentes."))
    # Un individual por paciente y terapeuta; pareja o familia (varios pacientes) es la excepción.
    if len(patients) == 1 and (
        # annotate antes del filtro por links: después contaría solo el vínculo filtrado (siempre 1).
        Record.objects.annotate(n=Count("links"))
        .filter(n=1, owner_id=request.user.pk, links__patient=patients[0], blocked_at__isnull=True)
        .exists()
    ):
        audit("expedientes.alta_duplicada", request=request, obj=patients[0])
        raise DeniedError(400, "duplicado", _("Este paciente ya tiene su expediente."))
    with transaction.atomic():
        latest = _store_key(request, body.record_uid, body, version=1)
        record = Record.objects.create(
            organization=_org(request), uid=body.record_uid, owner_id=request.user.pk
        )
        RecordPatient.objects.bulk_create(
            RecordPatient(organization=_org(request), record=record, patient=p) for p in patients
        )
        audit("expedientes.alta", request=request, obj=record, data={"pacientes": len(patients)})
    return _summary(record, latest)


def my_records(request: HttpRequest) -> "QuerySet[Record]":
    """Expedientes visibles donde la persona tiene entrega de la versión vigente.

    Todo en SQL: cargar a Python las llaves de todos mis expedientes tardaba ~0.3 s con 5,000."""
    current = RecordKey.objects.filter(record_uid=OuterRef(OuterRef("uid"))).order_by("-version")
    granted = RecordKeyGrant.objects.filter(
        user_id=request.user.pk,
        record_key__record_uid=OuterRef("uid"),
        record_key__version=Subquery(current.values("version")[:1]),
    )
    records = Record.objects.filter(Exists(granted), blocked_at__isnull=True)
    return records.exclude(links__patient__blocked_at__isnull=False).distinct()


def my_record_ids(request: HttpRequest) -> set[int]:
    """Los ids de `my_records`, una sola vez: Mi día filtra con ellos en Python en lugar de
    repetir la subconsulta de visibilidad en cada consulta (~10 ms cada una con 5,000)."""
    return set(my_records(request).values_list("id", flat=True))


def latest_keys(records: Sequence[Record]) -> dict[uuid.UUID, RecordKey]:
    """La versión vigente de la llave de cada expediente."""
    latest: dict[uuid.UUID, RecordKey] = {}
    for key in RecordKey.objects.filter(record_uid__in=[r.uid for r in records]).order_by("version"):
        latest[key.record_uid] = key
    return latest


@router.get("")
@requires("expedientes.ver")
def list_records(request: HttpRequest, paciente: int | None = None) -> list[dict[str, Any]]:
    """Expedientes a los que la persona tiene acceso (entrega de la versión vigente)."""
    if paciente is not None:
        _audit_blocked(request, [paciente])
    records = my_records(request)
    if paciente is not None:
        records = records.filter(links__patient_id=paciente)
    # Las mismas que muestra la línea de tiempo (firmadas y mis borradores): distingue expedientes.
    visible = Q(notes__signed_at__isnull=False) | Q(notes__author_id=request.user.pk)
    records = records.distinct().annotate(n_notas=Count("notes", filter=visible, distinct=True))
    records = records.select_related("owner").order_by("id")
    # «propio»: la página de casos compartidos muestra los que no son míos.
    mine = request.user.pk
    rows = list(records)
    latest = latest_keys(rows)
    out = [{**_summary(r, latest[r.uid]), "notas": r.n_notas, "propio": r.owner_id == mine} for r in rows]
    audit("expedientes.listar", request=request, data={"resultados": len(out)})
    return out


@router.get("/avisos")
@requires("expedientes.ver")
def list_share_notices(request: HttpRequest) -> list[dict[str, Any]]:
    """Expedientes que me compartieron y no he visto: la campana de Mi día.
    Si ya me quitaron el acceso, el aviso no sale."""
    notices = ShareNotice.objects.filter(user_id=request.user.pk, record__in=my_records(request))
    out = []
    for n in notices.select_related("sender", "record").order_by("-created_at"):
        patients = list(Patient.objects.filter(record_links__record_id=n.record_id).order_by("id"))
        out.append(
            {
                "uid": n.uid,
                "expediente": n.record.uid,
                "paciente": patients[0].pk if patients else None,
                "pacientes": [full_name(p) for p in patients],
                "de": n.sender.full_name,
                "creado": n.created_at,
            }
        )
    audit(
        "expedientes.avisos_listar",
        request=request,
        data={"resultados": len(out), "avisos": [str(n["uid"]) for n in out]},
    )
    return out


@router.post("/avisos/{uid}/visto")
@requires("expedientes.ver")
def see_share_notice(request: HttpRequest, uid: uuid.UUID) -> dict[str, Any]:
    notice = get_object_or_404(ShareNotice.objects.filter(user_id=request.user.pk), uid=uid)
    audit("expedientes.aviso_visto", request=request, obj=notice)
    notice.delete()
    return {}


@router.get("/{uid}")
@requires("expedientes.ver")
def get_record(request: HttpRequest, uid: uuid.UUID) -> dict[str, Any]:
    record, latest = _access(request, uid)
    audit("expedientes.ver", request=request, obj=record)
    return record_out(request, record, latest)


def grant_out(g: RecordKeyGrant) -> dict[str, Any]:
    """Una entrega de la llave del expediente, como la abre el navegador."""
    return {
        "key_id": g.record_key.key_id,
        "version": g.record_key.version,
        "sobre": b64e(bytes(g.env)),
        # El navegador verifica la firma antes de usar la llave.
        "firma": b64e(bytes(g.signature)) if g.signature else None,
        "firmado_por": g.signed_by_id,
        "firmante_publica": services.sign_key_of(g.signed_by_id),
    }


def record_out(request: HttpRequest, record: Record, latest: RecordKey) -> dict[str, Any]:
    """El expediente como lo ve quien tiene su llave: sobres, nunca texto clínico. Sin bitácora."""
    grants = RecordKeyGrant.objects.filter(
        record_key__record_uid=record.uid, user_id=request.user.pk
    ).select_related("record_key")
    latest_entries: dict[str, RecordEntry] = {}
    for entry in record.entries.order_by("version"):
        latest_entries[entry.section] = entry
    is_admin = request.membership.role == Role.ADMIN  # type: ignore[attr-defined]
    can_manage = record.owner_id == request.user.pk or is_admin
    return {
        **_summary(record, latest),
        # Quién tiene la llave vigente: solo para quien puede compartir y quitar acceso.
        "acceso": (
            sorted(RecordKeyGrant.objects.filter(record_key=latest).values_list("user_id", flat=True))
            if can_manage
            else None
        ),
        # Todas mis entregas: lo escrito con versiones anteriores de la llave se sigue leyendo.
        "llaves": [grant_out(g) for g in grants.order_by("record_key__version")],
        "secciones": {
            section: {
                "version": e.version,
                "sobre": b64e(bytes(e.env)),
                "autor": e.author_id,
                "fecha": e.created_at,
            }
            for section, e in latest_entries.items()
        },
        "adjuntos": [
            attachment_out(
                a,
                a.note.uid if a.note else a.addendum.note.uid if a.addendum else None,
                a.addendum.uid if a.addendum else None,
            )
            for a in record.attachments.select_related("note", "addendum__note").order_by("id")
        ],
    }


@router.post("/{uid}/secciones/{section}")
@requires("expedientes.editar")
def write_section(request: HttpRequest, uid: uuid.UUID, section: Section, body: SectionIn) -> dict[str, Any]:
    """Versión nueva de una sección. `version` debe ser la siguiente (si otra persona escribió
    antes, 409 y el cliente vuelve a leer): el contexto del sobre la incluye."""
    record, _latest = _access(request, uid)
    data = _decode(body.sobre)
    key_id = _envelope_key_id(data)
    with transaction.atomic():
        _writable_latest(record, key_id)
        last = (
            record.entries.filter(section=section)
            .order_by("-version")
            .values_list("version", flat=True)
            .first()
        )
        if body.version != (last or 0) + 1:
            raise DeniedError(409, "version", _("Alguien más guardó esta sección; vuelve a cargarla."))
        try:
            with transaction.atomic():
                RecordEntry.objects.create(
                    organization=_org(request),
                    record=record,
                    section=section,
                    version=body.version,
                    env=data,
                    author_id=request.user.pk,
                )
        except IntegrityError as exc:
            raise DeniedError(
                409, "version", _("Alguien más guardó esta sección; vuelve a cargarla.")
            ) from exc
        audit(
            "expedientes.seccion",
            request=request,
            obj=record,
            data={"seccion": section, "version": body.version},
        )
    return {"version": body.version}


@router.get("/{uid}/secciones/{section}")
@requires("expedientes.ver")
def section_history(request: HttpRequest, uid: uuid.UUID, section: Section) -> list[dict[str, Any]]:
    record, _latest = _access(request, uid)
    audit("expedientes.historial", request=request, obj=record, data={"seccion": section})
    return [
        {"version": e.version, "sobre": b64e(bytes(e.env)), "autor": e.author_id, "fecha": e.created_at}
        for e in record.entries.filter(section=section).order_by("version")
    ]


@router.post("/{uid}/acceso")
@requires("expedientes.compartir")
def grant_access(request: HttpRequest, uid: uuid.UUID, body: GrantIn) -> dict[str, str]:
    """Interconsulta: el responsable (o un admin) entrega la llave vigente a otro usuario clínico.
    Una entrega existente no se reemplaza."""
    record, latest = _access(request, uid)
    _manage(request, record)
    try:
        _client_grant(request, latest, body.usuario, body.sobre, body.firma)
    except services.InvalidKeyMaterialError as exc:
        raise _bad(exc) from exc
    _notify_share(request, record, body.usuario)
    return {}


def _notify_share(request: HttpRequest, record: Record, user_id: int) -> None:
    """Aviso en la campana, solo a quien ve pacientes: el supervisor llega por su página."""
    member = Membership.objects.filter(user_id=user_id).first()
    if member is None or not can(member.role, "pacientes.ver"):
        return
    notice, created = ShareNotice.objects.get_or_create(
        user_id=user_id,
        record=record,
        defaults={"organization": record.organization, "sender_id": request.user.pk},
    )
    if created:
        audit("expedientes.aviso_crear", request=request, obj=notice)


@router.delete("/{uid}/acceso/{user_id}")
@requires("expedientes.compartir")
def revoke_access(request: HttpRequest, uid: uuid.UUID, user_id: int) -> dict[str, Any]:
    record, latest = _access(request, uid)
    _manage(request, record)
    if user_id == record.owner_id:
        raise DeniedError(
            409, "responsable", _("No se le quita el acceso al responsable; reasígnalo primero.")
        )
    target = RecordKeyGrant.objects.filter(record_key=latest, user_id=user_id).select_related("user").first()
    if target is None:
        raise Http404
    new = services.revoke_record(latest, target.user, request)
    current = new or services.latest_record_key(uid) or latest
    return {"version_llave": current.version, "rotacion_pendiente": current.rotation_needed}


@router.post("/{uid}/llave")
@requires("expedientes.compartir")
def rotate_record_key(request: HttpRequest, uid: uuid.UUID, body: KeyIn) -> dict[str, Any]:
    """Versión siguiente de la llave, hecha por el cliente (limpia rotacion_pendiente).
    Debe incluir a todos los que hoy tienen acceso: quitar a alguien es DELETE /acceso."""
    record, latest = _access(request, uid)
    _manage(request, record)
    current = {
        str(u) for u in RecordKeyGrant.objects.filter(record_key=latest).values_list("user_id", flat=True)
    }
    missing = current - set(body.entregas)
    if missing:
        raise DeniedError(
            400, "llaves", _("Faltan entregas para: %(usuarios)s.") % {"usuarios": ", ".join(sorted(missing))}
        )
    new = _store_key(request, uid, body, version=latest.version + 1)
    return _summary(record, new)


@router.get("/{uid}/copia")
@requires("expedientes.reasignar")
def org_copy(request: HttpRequest, uid: uuid.UUID) -> dict[str, Any]:
    """Para que un administrador reasigne un expediente (política "clinic") aunque no tenga
    entrega: la copia de organización de la llave vigente, que abre con la llave de organización."""
    record = _record(request, uid)
    latest = services.latest_record_key(uid)
    if latest is None or latest.org_env is None:
        raise DeniedError(409, "sin_copia", _("Este expediente no tiene copia de organización."))
    audit("expedientes.copia_org", request=request, obj=record)
    return {"key_id": latest.key_id, "version": latest.version, "copia": b64e(bytes(latest.org_env))}


@router.post("/{uid}/responsable")
@requires("expedientes.reasignar")
def reassign(request: HttpRequest, uid: uuid.UUID, body: OwnerIn) -> dict[str, Any]:
    """Cambia el terapeuta responsable. Si aún no tiene acceso, el administrador manda su entrega
    (preparada con GET /copia)."""
    record = _record(request, uid)
    latest = services.latest_record_key(uid)
    if latest is None:
        raise Http404
    with transaction.atomic():
        has_grant = RecordKeyGrant.objects.filter(record_key=latest, user_id=body.usuario).exists()
        if not has_grant:
            if body.sobre is None:
                raise DeniedError(400, "llaves", _("El nuevo responsable no tiene acceso: manda su entrega."))
            try:
                _client_grant(request, latest, body.usuario, body.sobre, body.firma)
            except services.InvalidKeyMaterialError as exc:
                raise _bad(exc) from exc
        record.owner_id = body.usuario
        record.save(update_fields=["owner"])
        audit("expedientes.responsable", request=request, obj=record, data={"usuario": body.usuario})
    return _summary(record, latest)


def attachment_out(
    a: Attachment, note_uid: uuid.UUID | None, addendum_uid: uuid.UUID | None
) -> dict[str, Any]:
    """Lo que el navegador necesita para descifrarlo: su nota y anexo entran en el contexto."""
    return {
        "uid": a.uid,
        "meta": b64e(bytes(a.meta_env)),
        "tamano": a.size,
        "fecha": a.created_at,
        "nota": note_uid,
        "anexo": addendum_uid,
        "archivado": a.archived_at,
        # Firma de quien lo subió; la de su nota la cubre. Nula en los anteriores.
        "autor": a.author_id,
        "firma": b64e(bytes(a.author_signature)) if a.author_signature else None,
        "autor_firma_publica": services.sign_key_of(a.author_id),
    }


def sign_public_of(user: Any) -> bytes:
    """La pública de firma de quien firma algo ahora; sin ella no se acepta nada firmado."""
    found = UserKeys.objects.filter(user=user).values_list("sign_public_key", flat=True).first()
    if not found:
        raise DeniedError(
            409, "sin_firma", _("Tu navegador aún no registra tu llave de firma; vuelve a entrar.")
        )
    return bytes(found)


def _signed_note() -> DeniedError:
    return DeniedError(409, "firmada", _("La nota ya está firmada: sus adjuntos no cambian. Usa un anexo."))


def _draft_author(request: HttpRequest, note: Note) -> None:
    if note.signed_at is not None:
        raise _signed_note()
    if note.author_id != request.user.pk:
        raise DeniedError(403, "autor", _("Solo quien escribió el borrador puede cambiarlo o firmarlo."))


def _owner(
    request: HttpRequest, record: Record, note_uid: uuid.UUID | None, addendum_uid: uuid.UUID | None
) -> tuple[Note | None, NoteAddendum | None]:
    """Nota (borrador propio) o anexo al que va un adjunto (fase 9a). Bloquea la nota: firmarla
    espera a que termine la subida, y la subida ve si ya se firmó."""
    if note_uid is None:
        if addendum_uid is not None:
            raise DeniedError(400, "nota", _("Falta la nota del anexo."))
        return None, None
    note = Note.objects.select_for_update().filter(record=record, uid=note_uid).first()
    if note is None:
        raise Http404
    if addendum_uid is None:
        _draft_author(request, note)
        return note, None
    addendum = note.addenda.filter(uid=addendum_uid).first()
    if addendum is None:
        raise Http404
    return None, addendum


def _audit_data(a: Attachment, note_uid: uuid.UUID | None, addendum_uid: uuid.UUID | None) -> dict[str, str]:
    data = {"adjunto": str(a.uid)}
    if note_uid:
        data["nota"] = str(note_uid)
    if addendum_uid:
        data["anexo"] = str(addendum_uid)
    return data


def _audio_allowed(request: HttpRequest, record: Record) -> None:
    """Audio de la sesión (fase 13f): solo con el interruptor de quien sube y el
    consentimiento de grabación vigente. El servidor no ve el contenido: lo que limita es esto."""
    if not request.membership.guardar_audio:  # type: ignore[attr-defined]
        raise DeniedError(403, "audio", _("Tu ajuste es descartar el audio de las sesiones."))
    if not Consent.current(record, Consent.Kind.GRABACION):
        raise DeniedError(
            403,
            "sin_consentimiento",
            _("El paciente no ha firmado el consentimiento de grabación o lo revocó."),
        )


def _size_limit(audio: bool) -> tuple[int, str]:
    """Bytes permitidos y el mensaje si se pasan. El audio tiene su propio límite (el de la transcripción)."""
    if audio:
        mb = settings.TRANSCRIPCION_MAX_MB
        return mb * 1024 * 1024 + ENVELOPE_OVERHEAD, _("El audio pasa de %(mb)s MB.") % {"mb": mb}
    mb = settings.ADJUNTO_MAX_MB
    return mb * 1024 * 1024 + ENVELOPE_OVERHEAD, _("El adjunto pasa de %(mb)s MB.") % {"mb": mb}


@router.post("/{uid}/adjuntos")
@requires("expedientes.editar")
def upload_attachment(
    request: HttpRequest,
    uid: uuid.UUID,
    adjunto_uid: Form[uuid.UUID],
    meta: Form[str],
    archivo: File[UploadedFile],
    firma: Form[str],
    nota: Form[uuid.UUID | None] = None,
    anexo: Form[uuid.UUID | None] = None,
    audio: bool = False,
) -> dict[str, Any]:
    """Adjunto cifrado por el cliente. El tipo (PDF, JPEG, PNG) lo revisó el cliente antes de
    cifrar; aquí solo se puede revisar el tamaño y que el sobre sea de la llave vigente.
    (El tamaño del cuerpo ya lo limita UploadSizeLimitMiddleware antes de recibirlo.)

    Con `nota`, va a ese borrador (solo su autor); con `nota` y `anexo`, a ese anexo (cualquiera
    con acceso). A una nota firmada no: 409. El navegador lo cifró con su nota en el contexto y lo
    firmó quien sube (`firma`, sobre signing.attachment_message).

    Con `?audio=1`, el audio de la sesión (fase 13f): pide el interruptor y el consentimiento
    de grabación, y tiene su propio límite de tamaño."""
    record, _latest = _access(request, uid)
    if audio:
        _audio_allowed(request, record)
    limit, too_big = _size_limit(audio)
    if archivo.size is None or archivo.size > limit:
        raise DeniedError(413, "tamano", too_big)
    content = archivo.read()
    meta_env = _decode(meta)
    key_id = _envelope_key_id(content)
    if _envelope_key_id(meta_env) != key_id:
        raise _bad(ValueError("key_id"))
    path = f"{record.organization_id}/{record.uid}/{adjunto_uid}.bin"
    files = storage()
    if Attachment.unscoped.filter(uid=adjunto_uid).exists() or files.exists(path):
        raise DeniedError(409, "adjunto", _("Ese adjunto ya existe."))
    signature = _decode(firma)
    message = signing.attachment_message(record.uid, nota, anexo, adjunto_uid, meta_env, content)
    if not signing.verify(sign_public_of(request.user), message, signature):
        raise DeniedError(400, "firma", _("La firma no corresponde a este adjunto."))
    saved = files.save(path, ContentFile(content))
    try:
        if saved != path:  # otro proceso guardó el mismo uid al mismo tiempo
            raise DeniedError(409, "adjunto", _("Ese adjunto ya existe."))
        with transaction.atomic():
            _writable_latest(record, key_id)
            note, addendum = _owner(request, record, nota, anexo)
            attachment = Attachment.objects.create(
                organization=_org(request),
                uid=adjunto_uid,
                record=record,
                note=note,
                addendum=addendum,
                path=path,
                meta_env=meta_env,
                author_signature=signature,
                size=len(content),
                author_id=request.user.pk,
            )
            data: dict[str, Any] = _audit_data(attachment, nota, anexo)
            if audio:
                data["audio"] = True
            audit("expedientes.adjunto", request=request, obj=record, data=data)
    except BaseException:
        files.delete(saved)  # ni archivos sin fila ni filas sin archivo
        raise
    return {"uid": attachment.uid, "tamano": attachment.size}


@router.get("/{uid}/adjuntos/{attachment_uid}")
@requires("expedientes.ver")
def download_attachment(request: HttpRequest, uid: uuid.UUID, attachment_uid: uuid.UUID) -> FileResponse:
    record, _latest = _access(request, uid)
    attachment = (
        record.attachments.select_related("note", "addendum__note").filter(uid=attachment_uid).first()
    )
    files = storage()
    if attachment is None or not files.exists(attachment.path):
        raise Http404
    addendum = attachment.addendum
    note_uid = attachment.note.uid if attachment.note else addendum.note.uid if addendum else None
    data = _audit_data(attachment, note_uid, addendum.uid if addendum else None)
    audit("expedientes.adjunto_descarga", request=request, obj=record, data=data)
    response = FileResponse(files.open(attachment.path, "rb"), content_type="application/octet-stream")
    response["Cache-Control"] = "private, no-store"  # ni el sobre cifrado queda en caché (fase 13g)
    return response


@router.post("/{uid}/adjuntos/{attachment_uid}/archivar")
@requires("expedientes.editar")
def archive_attachment(request: HttpRequest, uid: uuid.UUID, attachment_uid: uuid.UUID) -> dict[str, Any]:
    """Archivar, no borrar (NOM-004): se sigue listando y descargando. Uno de una nota firmada no
    se toca (409); uno de un borrador, solo su autor."""
    record, _latest = _access(request, uid)
    with transaction.atomic():
        attachment = (
            record.attachments.select_for_update(of=("self",))  # PG no bloquea el lado nulo de un JOIN
            .select_related("addendum__note")
            .filter(uid=attachment_uid)
            .first()
        )
        if attachment is None:
            raise Http404
        note = Note.objects.select_for_update().filter(pk=attachment.note_id).first()
        if note is not None:
            _draft_author(request, note)
        if attachment.archived_at is not None:
            raise DeniedError(409, "archivado", _("Ese adjunto ya está archivado."))
        attachment.archived_at = timezone.now()
        attachment.save(update_fields=["archived_at"])
        addendum = attachment.addendum
        note_uid = note.uid if note else addendum.note.uid if addendum else None
        data = _audit_data(attachment, note_uid, addendum.uid if addendum else None)
        audit("expedientes.adjunto_archivar", request=request, obj=record, data=data)
    return {"uid": attachment.uid, "archivado": attachment.archived_at}


@catalog_router.get("/cie")
@requires("catalogos.ver")
def search_cie(
    request: HttpRequest, q: str = "", version: Literal["cie10", "cie11"] = "cie10"
) -> list[dict[str, str]]:
    codes = CieCode.objects.filter(version=version)
    if q:
        codes = codes.filter(code__istartswith=q) | codes.filter(description__icontains=q)
    return [
        {"clave": c.code, "descripcion": c.description, "uri": c.uri} for c in codes.order_by("code")[:50]
    ]
