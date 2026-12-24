"""Exportación de datos (fase 12a).

El servidor no arma el archivo: la capa clínica solo se abre en el navegador. Aquí se
registra la exportación y se entregan, en dos endpoints, la capa A ya descifrada y los sobres de
la capa B tal cual. Cada entrega queda en la bitácora. Los datos solo salen con una exportación
aprobada, propia y vigente (`_usable`). En multiusuario la aprueba otro admin (12b).
"""

import uuid
from datetime import timedelta
from typing import Any, Literal

from django.db.models import Q
from django.http import Http404, HttpRequest
from django.utils import timezone
from django.utils.translation import gettext as _
from ninja import Router, Schema

from apps.assessments.api import _result_out
from apps.assessments.models import Result
from apps.audit.services import record as audit
from apps.crypto.keys import b64e
from apps.crypto.services import sign_key_of
from apps.finance import api as finance
from apps.orgs.models import Membership, Organization, Role, Room
from apps.orgs.permissions import DeniedError, requires
from apps.patients.api import _out as patient_out
from apps.patients.models import Patient
from apps.patients.services import get_data
from apps.records.api import latest_keys, my_records, record_out
from apps.records.consents import _out as consent_out
from apps.records.models import Consent
from apps.records.notes import _note_out, _task_out, visible_notes
from apps.scheduling import api as agenda
from apps.scheduling.models import AppointmentType, Payment
from apps.templates_engine.models import Template, TemplateVersion
from apps.transfers.models import Export

router = Router(tags=["exportaciones"])

PAGE = 200
TTL = timedelta(hours=1)  # para descargar, desde que se aprueba
TTL_PENDIENTE = timedelta(hours=24)  # para que otro admin la apruebe


class ExportIn(Schema):
    tipo: Literal["abierta", "paquete"]


def _autoaprueba(request: HttpRequest) -> bool:
    """Monousuario, o nadie más puede aprobarla: no hay otro admin activo (decisión de 12b)."""
    org = request.membership.organization  # type: ignore[attr-defined]
    if org.mode == Organization.Mode.MONO:
        return True
    otros = Membership.objects.filter(role=Role.ADMIN, user__is_active=True).exclude(user=request.user)
    return not otros.exists()


@router.post("")
@requires("exportar")
def create_export(request: HttpRequest, body: ExportIn) -> dict[str, Any]:
    now = timezone.now()
    sola = _autoaprueba(request)
    export = Export.objects.create(
        organization=request.membership.organization,  # type: ignore[attr-defined]
        kind=body.tipo,
        requested_by=request.user,
        approved_by=request.user if sola else None,
        approved_at=now if sola else None,
        expires_at=now + (TTL if sola else TTL_PENDIENTE),
    )
    data = {"exportacion": str(export.uid), "tipo": body.tipo, "autoaprobada": sola}
    audit("exportacion.crear", request=request, data=data)
    return {"uid": export.uid, "caduca": export.expires_at, "aprobada": sola}


def _listed(e: Export) -> dict[str, Any]:
    return {
        "uid": e.uid,
        "tipo": e.kind,
        "solicito": e.requested_by.full_name,
        "creada": e.created_at,
        "caduca": e.expires_at,
        "aprobada": e.approved_at is not None,
    }


@router.get("")
@requires("exportar")
def list_exports(request: HttpRequest) -> dict[str, list[dict[str, Any]]]:
    """Mis exportaciones vigentes y, para un admin, las de otros por aprobar. Solo metadatos."""
    vigentes = Export.objects.filter(expires_at__gt=timezone.now()).select_related("requested_by")
    mias = vigentes.filter(requested_by=request.user).order_by("-created_at")
    por_aprobar = []
    if request.membership.role == Role.ADMIN:  # type: ignore[attr-defined]
        pendientes = vigentes.filter(approved_at__isnull=True).exclude(requested_by=request.user)
        por_aprobar = [_listed(e) for e in pendientes.order_by("created_at")]
    return {"mias": [_listed(e) for e in mias], "por_aprobar": por_aprobar}


@router.post("/{uid}/aprobar")
@requires("exportar.aprobar")
def approve(request: HttpRequest, uid: uuid.UUID) -> dict[str, Any]:
    export: Export | None = Export.objects.filter(uid=uid).first()
    if export is None:
        raise Http404
    if export.requested_by_id == request.user.pk:
        raise DeniedError(403, "propia", _("Otra persona tiene que aprobar tu exportación."))
    if export.approved_at is not None:
        raise DeniedError(409, "aprobada", _("Esta exportación ya está aprobada."))
    now = timezone.now()
    if export.expires_at <= now:
        raise DeniedError(410, "caducada", _("La solicitud caducó. Quien la pidió debe volver a empezarla."))
    export.approved_by_id, export.approved_at, export.expires_at = request.user.pk, now, now + TTL
    export.save(update_fields=["approved_by", "approved_at", "expires_at"])
    data = {"exportacion": str(uid), "solicito": export.requested_by_id}
    audit("exportacion.aprobar", request=request, data=data)
    return {"uid": export.uid, "caduca": export.expires_at}


def _usable(request: HttpRequest, uid: uuid.UUID) -> Export:
    export: Export | None = Export.objects.filter(uid=uid).first()
    if export is None:
        raise Http404
    if export.requested_by_id != request.user.pk:
        raise DeniedError(403, "exportacion", _("Esta exportación no es tuya."))
    if export.approved_at is None:
        raise DeniedError(403, "pendiente", _("La exportación espera la aprobación de otro admin."))
    if export.expires_at <= timezone.now():
        raise DeniedError(410, "caducada", _("La exportación caducó. Vuelve a empezarla."))
    return export


@router.get("/{uid}/capa-a")
@requires("exportar")
def layer_a(request: HttpRequest, uid: uuid.UUID) -> dict[str, Any]:
    """Pacientes (también archivados), tipos de cita, citas, pagos y gastos que la persona ya ve."""
    _usable(request, uid)
    pacientes = [patient_out(p, get_data(p)) for p in Patient.objects.order_by("id")]
    citas_qs = agenda._visible()
    if agenda._is_therapist(request):
        citas_qs = citas_qs.filter(therapist_id=request.user.pk)
    # Precio congelado y fecha de anulación: la importación (12c) los necesita para dejarlo idéntico.
    citas = [{**agenda._out(a), "precio": a.price} for a in citas_qs.order_by("start")]
    pagos = [
        {**agenda._pago_out(p), "cita": p.appointment.uid, "anulado_el": p.voided_at}
        for p in Payment.objects.filter(appointment__in=citas_qs)
        .select_related("appointment")
        .order_by("number")
    ]
    gastos = [finance._out(g) for g in finance._visible(request)]
    tipos = [agenda._type_out(t) for t in AppointmentType.objects.order_by("id")]
    counts = {"pacientes": len(pacientes), "citas": len(citas), "pagos": len(pagos), "gastos": len(gastos)}
    audit("exportacion.capa_a", request=request, data={"exportacion": str(uid), **counts})
    return {
        "pacientes": pacientes,
        "tipos": tipos,
        "citas": citas,
        "pagos": pagos,
        "gastos": gastos,
        "salas": [
            {"id": r.pk, "nombre": r.name, "consultorio": r.location.name, "direccion": r.location.address}
            for r in Room.objects.select_related("location").order_by("id")
        ],
        "personas": _people(),
        "plantillas": _templates(request),
        "yo": request.user.pk,
    }


def _people() -> list[dict[str, Any]]:
    """Quienes pueden aparecer como autores: nombre, cédula y pública de firma (capa A)."""
    users = Membership.objects.select_related("user").order_by("user_id")
    return [
        {
            "id": m.user_id,
            "nombre": m.user.full_name,
            "cedula": m.user.professional_id,
            "firma_publica": sign_key_of(m.user_id),
        }
        for m in users
    ]


def _templates(request: HttpRequest) -> list[dict[str, Any]]:
    """Todas las versiones visibles. Las incluidas se emparejan por clave; las propias llevan su fuente."""
    org_id = request.membership.organization_id  # type: ignore[attr-defined]
    visible = Template.objects.filter(Q(organization_id=org_id) | Q(organization__isnull=True))
    versions = TemplateVersion.objects.filter(template__in=visible).select_related("template")
    return [
        {
            "id": v.pk,
            "plantilla": v.template_id,
            "clave": v.template.key,
            "tipo": v.template.kind,
            "version": v.version,
            "propia": not v.template.builtin,
            "fuente": "" if v.template.builtin else v.source,
        }
        for v in versions.order_by("template_id", "version")
    ]


@router.get("/{uid}/expedientes")
@requires("exportar")
def records(request: HttpRequest, uid: uuid.UUID, despues: int = 0) -> dict[str, Any]:
    """Una página de expedientes con entrega de llave: solo sobres, como en las vistas de cada uno."""
    _usable(request, uid)
    found = my_records(request)
    page = list(found.filter(id__gt=despues).order_by("id")[: PAGE + 1])
    more = len(page) > PAGE
    page = page[:PAGE]
    latest = latest_keys(page)
    # shortcut: ~6 consultas por expediente (~30k con 5,000); prefetch si se nota lento.
    out = [
        {
            **record_out(request, r, latest[r.uid]),
            "historial": [
                {
                    "seccion": e.section,
                    "version": e.version,
                    "sobre": b64e(bytes(e.env)),
                    "autor": e.author_id,
                    "fecha": e.created_at,
                }
                for e in r.entries.order_by("section", "version")
            ],
            "notas": [_note_out(n) for n in visible_notes(request, r)],
            "pruebas": [
                _result_out(x)
                for x in Result.objects.filter(record=r)
                .select_related("template_version__template")
                .order_by("applied_at", "id")
            ],
            "consentimientos": [consent_out(c) for c in Consent.objects.filter(record=r)],
            "tareas": [_task_out(t) for t in r.tasks.order_by("due_date", "id")],
        }
        for r in page
    ]
    data = {"exportacion": str(uid), "expedientes": [str(r.uid) for r in page]}
    audit("exportacion.expedientes", request=request, data=data)
    return {"expedientes": out, "siguiente": page[-1].pk if more else None}
