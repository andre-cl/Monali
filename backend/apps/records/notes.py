"""Notas, anexos, tareas y tablero (fase 4). Mismas reglas que el resto del expediente
(apps/records/api.py): solo sobres que cifró el cliente, rol clínico + entrega vigente.

Nota: borrador (PUT con `rev` siguiente) -> firmar (inmutable; hash del sobre en la bitácora)
-> anexos fechados. Solo quien escribió una nota ve su borrador, lo edita, lo firma o lo borra.
"""

import hashlib
import uuid
from datetime import date
from typing import Any, Literal

from django.db import IntegrityError, transaction
from django.db.models import Exists, OuterRef, QuerySet, Subquery
from django.http import Http404, HttpRequest
from django.utils import timezone
from django.utils.translation import gettext as _
from ninja import Router, Schema

from apps.assessments.models import Result
from apps.audit.services import record as audit
from apps.crypto import services, signing
from apps.crypto.keys import b64e
from apps.notifications.services import notify
from apps.orgs.permissions import DeniedError, requires
from apps.patients.models import Patient
from apps.patients.services import full_name, get_data, mark_attended
from apps.records.api import (
    _access,
    _decode,
    _envelope_key_id,
    _org,
    _writable_latest,
    attachment_out,
    my_record_ids,
    router,
    sign_public_of,
)
from apps.records.models import Note, NoteAddendum, PatientTask, Record, RecordPatient
from apps.templates_engine.models import Template, TemplateVersion

dashboard_router = Router(tags=["tablero"])


class NoteIn(Schema):
    rev: int
    sobre: str
    plantilla: int
    version_plantilla: int
    con_alerta: bool


class SignIn(Schema):
    rev: int
    firma: str  # Ed25519 del autor sobre signing.note_message_v2(...)


class PdfIn(Schema):
    tipo: Literal["nota", "expediente", "resumen"]
    nota: uuid.UUID | None = None


class AddendumIn(Schema):
    uid: uuid.UUID
    sobre: str


class TaskIn(Schema):
    rev: int
    sobre: str
    fecha_limite: date | None = None
    estado: PatientTask.Status = PatientTask.Status.PENDIENTE
    enviar_al_paciente: bool = False
    paciente: int | None = None


def _stale() -> DeniedError:
    return DeniedError(409, "version", _("Alguien más guardó esto; vuelve a cargarlo."))


def _signed() -> DeniedError:
    return DeniedError(409, "firmada", _("La nota ya está firmada: no cambia. Agrega un anexo."))


def _template_version(request: HttpRequest, body: NoteIn) -> TemplateVersion:
    org_id = request.membership.organization_id  # type: ignore[attr-defined]
    found = TemplateVersion.objects.filter(
        template__in=Template.visible_to(org_id), template_id=body.plantilla, version=body.version_plantilla
    ).first()
    if found is None:
        raise DeniedError(400, "plantilla", _("Esa versión de plantilla no existe."))
    return found


def _note(record: Record, note_uid: uuid.UUID, user_id: int | None, *, lock: bool = False) -> Note | None:
    notes = Note.objects.select_for_update() if lock else Note.objects
    note: Note | None = notes.filter(record=record, uid=note_uid).first()
    if note is not None and note.signed_at is None and note.author_id != user_id:
        raise DeniedError(403, "autor", _("Solo quien escribió el borrador puede cambiarlo o firmarlo."))
    return note


def _note_out(note: Note) -> dict[str, Any]:
    version = note.template_version
    return {
        "uid": note.uid,
        "autor": note.author_id,
        # Capa A, para el PDF: quien no ve a sus colegas en "miembros" igual firma con su nombre.
        "autor_nombre": note.author.full_name,
        "autor_cedula": note.author.cedula_para_documentos(),
        "plantilla": version.template_id,
        "version_plantilla": version.version,
        "rev": note.rev,
        "sobre": b64e(bytes(note.env)),
        "con_alerta": note.has_alert,
        "firmada": note.signed_at is not None,
        "fecha_firma": note.signed_at,
        "sha256": note.env_sha256 or None,
        # Firma del autor; el navegador la verifica con su pública de firma (nula en datos sintéticos).
        "firma_autor": b64e(bytes(note.author_signature)) if note.author_signature else None,
        "autor_firma_publica": services.sign_key_of(note.author_id),
        "creada": note.created_at,
        "actualizada": note.updated_at,
        "anexos": [
            {
                "uid": a.uid,
                "autor": a.author_id,
                "sobre": b64e(bytes(a.env)),
                "fecha": a.created_at,
                "adjuntos": [attachment_out(f, note.uid, a.uid) for f in a.attachments.all()],
            }
            for a in note.addenda.all()
        ],
        "adjuntos": [attachment_out(f, note.uid, None) for f in note.attachments.all()],
    }


def visible_notes(request: HttpRequest, record: Record) -> "QuerySet[Note]":
    notes = record.notes.filter(signed_at__isnull=False) | record.notes.filter(author_id=request.user.pk)
    return (
        notes.select_related("template_version", "author")
        .prefetch_related("author__postgrados", "attachments", "addenda__attachments")
        .order_by("created_at", "id")
    )


@router.get("/{uid}/notas")
@requires("expedientes.ver")
def list_notes(request: HttpRequest, uid: uuid.UUID) -> list[dict[str, Any]]:
    """Línea de tiempo: las firmadas y mis borradores."""
    record, _latest = _access(request, uid)
    # shortcut: sin paginar; con 25 notas por expediente tarda ~15 ms (p95 180 ms con 30 usuarios).
    # Con cientos de notas por expediente, paginar por fecha.
    out = [_note_out(n) for n in visible_notes(request, record)]
    audit("notas.listar", request=request, obj=record, data={"resultados": len(out)})
    return out


@router.post("/{uid}/pdf", response={204: None})
@requires("expedientes.ver")
def export_pdf(request: HttpRequest, uid: uuid.UUID, body: PdfIn) -> tuple[int, None]:
    """El PDF se arma en el navegador; aquí solo queda en la bitácora."""
    record, _latest = _access(request, uid)
    data: dict[str, str] = {"tipo": body.tipo}
    if body.tipo == "nota":
        # Solo firmadas: el PDF lleva el hash de la firma.
        if body.nota is None or not record.notes.filter(uid=body.nota, signed_at__isnull=False).exists():
            raise Http404
        data["nota"] = str(body.nota)
    audit("expedientes.pdf", request=request, obj=record, data=data)
    return 204, None


@router.put("/{uid}/notas/{note_uid}")
@requires("expedientes.editar")
def save_draft(request: HttpRequest, uid: uuid.UUID, note_uid: uuid.UUID, body: NoteIn) -> dict[str, Any]:
    """Crea (rev 1) o reescribe un borrador (rev siguiente). Autoguardado del editor."""
    record, _latest = _access(request, uid)
    data = _decode(body.sobre)
    key_id = _envelope_key_id(data)
    version = _template_version(request, body)
    with transaction.atomic():
        _writable_latest(record, key_id)
        note = _note(record, note_uid, request.user.pk, lock=True)
        if note is not None and note.signed_at is not None:
            raise _signed()
        if body.rev != (note.rev if note else 0) + 1:
            raise _stale()
        if note is None:
            try:
                with transaction.atomic():
                    note = Note.objects.create(
                        organization=_org(request),
                        uid=note_uid,
                        record=record,
                        author_id=request.user.pk,
                        template_version=version,
                        rev=1,
                        env=data,
                        has_alert=body.con_alerta,
                    )
            except IntegrityError as exc:  # el mismo uid en otro expediente, o dos altas a la vez
                raise _stale() from exc
        else:
            note.template_version, note.rev, note.env = version, body.rev, data
            note.has_alert, note.updated_at = body.con_alerta, timezone.now()
            note.save()
        audit("notas.borrador", request=request, obj=record, data={"nota": str(note_uid), "rev": body.rev})
    return _note_out(note)


@router.post("/{uid}/notas/{note_uid}/firmar")
@requires("expedientes.editar")
def sign(request: HttpRequest, uid: uuid.UUID, note_uid: uuid.UUID, body: SignIn) -> dict[str, Any]:
    """Firma la `rev` que la persona tiene a la vista. Después no cambia nunca."""
    record, _latest = _access(request, uid)
    with transaction.atomic():
        note = _note(record, note_uid, request.user.pk, lock=True)
        if note is None:
            raise Http404
        if note.signed_at is not None:
            raise _signed()
        if body.rev != note.rev:
            raise _stale()
        signature = _decode(body.firma)
        # v2: la nota y las firmas de sus adjuntos. Con la nota bloqueada no entra uno a medias.
        attached = note.attachments.values_list("uid", "author_signature")
        message = signing.note_message_v2(record.uid, note.uid, note.rev, bytes(note.env), attached)
        if not signing.verify(sign_public_of(request.user), message, signature):
            raise DeniedError(400, "firma", _("La firma no corresponde a esta nota."))
        note.author_signature = signature
        note.signed_at = timezone.now()
        # Hash del TEXTO CIFRADO: el servidor no ve el claro. Queda en la bitácora encadenada.
        note.env_sha256 = hashlib.sha256(bytes(note.env)).hexdigest()
        note.save()
        # La conservación (NOM-004) corre desde la última atención: una nota firmada es una.
        mark_attended(record.links.values("patient_id"), note.signed_at)
        audit(
            "notas.firmada",
            request=request,
            obj=record,
            data={"nota": str(note_uid), "sha256": note.env_sha256},
        )
    return _note_out(note)


@router.delete("/{uid}/notas/{note_uid}")
@requires("expedientes.editar")
def delete_draft(request: HttpRequest, uid: uuid.UUID, note_uid: uuid.UUID) -> dict[str, Any]:
    record, _latest = _access(request, uid)
    with transaction.atomic():
        note = _note(record, note_uid, request.user.pk, lock=True)
        if note is None:
            raise Http404
        if note.signed_at is not None:
            raise _signed()
        note.delete()
        audit("notas.borrar_borrador", request=request, obj=record, data={"nota": str(note_uid)})
    return {}


@router.post("/{uid}/notas/{note_uid}/anexos")
@requires("expedientes.editar")
def add_addendum(
    request: HttpRequest, uid: uuid.UUID, note_uid: uuid.UUID, body: AddendumIn
) -> dict[str, Any]:
    """Anexo fechado a una nota firmada (cualquiera con acceso al expediente)."""
    record, _latest = _access(request, uid)
    data = _decode(body.sobre)
    key_id = _envelope_key_id(data)
    with transaction.atomic():
        _writable_latest(record, key_id)
        note = Note.objects.filter(record=record, uid=note_uid, signed_at__isnull=False).first()
        if note is None:
            if Note.objects.filter(record=record, uid=note_uid).exists():
                raise DeniedError(409, "borrador", _("Firma la nota antes de agregarle anexos."))
            raise Http404
        try:
            with transaction.atomic():
                addendum = NoteAddendum.objects.create(
                    organization=_org(request), uid=body.uid, note=note, env=data, author_id=request.user.pk
                )
        except IntegrityError as exc:
            raise DeniedError(409, "anexo", _("Ese anexo ya existe.")) from exc
        audit(
            "notas.anexo", request=request, obj=record, data={"nota": str(note_uid), "anexo": str(body.uid)}
        )
    return {"uid": addendum.uid, "fecha": addendum.created_at}


# --- Tareas para el paciente ---


def _task_out(task: PatientTask) -> dict[str, Any]:
    return {
        "uid": task.uid,
        "autor": task.author_id,
        "paciente": task.patient_id,
        "rev": task.rev,
        "sobre": b64e(bytes(task.env)),
        "fecha_limite": task.due_date,
        "estado": task.status,
        "enviar_al_paciente": task.send_to_patient,
        "actualizada": task.updated_at,
    }


@router.get("/{uid}/tareas")
@requires("expedientes.ver")
def list_tasks(request: HttpRequest, uid: uuid.UUID) -> list[dict[str, Any]]:
    record, _latest = _access(request, uid)
    out = [_task_out(t) for t in record.tasks.order_by("due_date", "id")]
    audit("tareas.listar", request=request, obj=record, data={"resultados": len(out)})
    return out


@router.put("/{uid}/tareas/{task_uid}")
@requires("expedientes.editar")
def save_task(request: HttpRequest, uid: uuid.UUID, task_uid: uuid.UUID, body: TaskIn) -> dict[str, Any]:
    """Crea (rev 1) o actualiza (rev siguiente) una tarea. La descripción viene cifrada."""
    record, _latest = _access(request, uid)
    data = _decode(body.sobre)
    key_id = _envelope_key_id(data)
    if body.paciente is not None and not record.links.filter(patient_id=body.paciente).exists():
        raise DeniedError(400, "paciente", _("La persona no es paciente de este expediente."))
    with transaction.atomic():
        _writable_latest(record, key_id)
        task = PatientTask.objects.select_for_update().filter(record=record, uid=task_uid).first()
        if body.rev != (task.rev if task else 0) + 1:
            raise _stale()
        # Avisa solo cuando el envío se activa (o la tarea nace con él), no en cada edición.
        avisar = (
            body.enviar_al_paciente
            and body.paciente is not None
            and body.estado == PatientTask.Status.PENDIENTE
            and (task is None or not task.send_to_patient)
        )
        fields = {
            "rev": body.rev,
            "env": data,
            "due_date": body.fecha_limite,
            "status": body.estado,
            "send_to_patient": body.enviar_al_paciente,
            "patient_id": body.paciente,
            "updated_at": timezone.now(),
        }
        if task is None:
            try:
                with transaction.atomic():
                    task = PatientTask.objects.create(
                        organization=_org(request),
                        uid=task_uid,
                        record=record,
                        author_id=request.user.pk,
                        **fields,
                    )
            except IntegrityError as exc:
                raise _stale() from exc
        else:
            for name, value in fields.items():
                setattr(task, name, value)
            task.save()
        audit(
            "tareas.guardar",
            request=request,
            obj=record,
            data={"tarea": str(task_uid), "estado": body.estado},
        )
        paciente = (
            Patient.objects.filter(pk=body.paciente).first() if avisar and body.paciente else None
        )  # sin bloqueados ARCO
        if paciente is not None:
            # El aviso no lleva el contenido: la descripción solo la lee la persona, cifrada.
            notify(_org(request), "tarea_asignada", get_data(paciente), ref=str(task_uid))
    return _task_out(task)


# --- Tablero ---


@dashboard_router.get("")
@requires("expedientes.ver")
def dashboard(request: HttpRequest) -> dict[str, Any]:
    out = attention(request)
    counts = {k: len(v) for k, v in out.items() if isinstance(v, list)}
    audit("tablero.ver", request=request, data={**counts, "borradores": out["borradores_total"]})
    return out


# Los borradores más recientes que muestra el tablero; el resto solo cuenta (prueba de carga, 14d).
DRAFTS_SHOWN = 50


def attention(request: HttpRequest, visible: set[int] | None = None) -> dict[str, Any]:
    """Lo que necesita atención en mis expedientes (`visible`: ids de `my_record_ids`). Una alerta
    es la de la ÚLTIMA nota firmada de cada expediente: si una nota posterior ya no la trae, deja
    de mostrarse. El navegador descifra cuál alerta es; el servidor solo sabe que hay una."""
    visible = my_record_ids(request) if visible is None else visible
    # Solo columnas en claro: nunca se cargan los sobres.
    latest_signed = Note.objects.filter(record=OuterRef("pk"), signed_at__isnull=False).order_by(
        "-signed_at", "-id"
    )
    with_alert = (
        Record.objects.annotate(
            alert=Subquery(latest_signed.values("has_alert")[:1]),
            note=Subquery(latest_signed.values("uid")[:1]),
            signed=Subquery(latest_signed.values("signed_at")[:1]),
        )
        .filter(alert=True)
        .order_by("-signed")
        .values_list("id", "uid", "note", "signed")
    )
    # Pruebas: la alerta del resultado más reciente de CADA prueba (un GAD-7 no apaga un PHQ-9).
    newer = Result.objects.filter(
        record_id=OuterRef("record_id"),
        template_version__template_id=OuterRef("template_version__template_id"),
        applied_at__gt=OuterRef("applied_at"),
    )
    result_alerts = (
        Result.objects.filter(has_alert=True)
        .exclude(Exists(newer))
        .order_by("-applied_at")
        .values_list("record_id", "record__uid", "uid", "template_version__template__key", "applied_at")
    )
    drafts = (
        Note.objects.filter(signed_at__isnull=True, author_id=request.user.pk)
        .order_by("-updated_at", "-id")
        .values_list("record_id", "record__uid", "uid", "updated_at")
    )
    # Filtrar en Python, como las demás: un IN con miles de expedientes visibles es más lento.
    my_drafts = [
        {"expediente": uid, "nota": note, "actualizada": updated}
        for rid, uid, note, updated in drafts
        if rid in visible
    ]
    overdue = (
        PatientTask.objects.filter(status=PatientTask.Status.PENDIENTE, due_date__lt=timezone.localdate())
        .order_by("due_date")
        .values_list("record_id", "record__uid", "uid", "due_date")
    )
    out: dict[str, Any] = {
        "alertas": [
            {"expediente": uid, "nota": note, "fecha": signed}
            for rid, uid, note, signed in with_alert
            if rid in visible
        ]
        + [
            {"expediente": uid, "resultado": result, "prueba": key, "fecha": applied}
            for rid, uid, result, key, applied in result_alerts
            if rid in visible
        ],
        "borradores": my_drafts[:DRAFTS_SHOWN],
        "tareas_vencidas": [
            {"expediente": uid, "tarea": task, "fecha_limite": due}
            for rid, uid, task, due in overdue
            if rid in visible
        ],
    }
    items = [x for xs in out.values() for x in xs]
    out["borradores_total"] = len(my_drafts)
    # Solo los nombres que se muestran: descifrar los de todos mis expedientes es O(n).
    names = _names(
        list(Record.objects.filter(uid__in={x["expediente"] for x in items}).values_list("id", flat=True))
    )
    for item in items:
        item["paciente_nombre"] = names.get(item["expediente"], "")
    return out


def _names(record_ids: list[int]) -> dict[uuid.UUID, str]:
    """Nombre de los pacientes de cada expediente; varios (pareja, familia) van con «, »."""
    names: dict[uuid.UUID, list[str]] = {}
    links = RecordPatient.objects.filter(record_id__in=record_ids).select_related("record", "patient")
    for link in links.order_by("id"):
        names.setdefault(link.record.uid, []).append(full_name(link.patient))
    return {uid: ", ".join(n) for uid, n in names.items()}
