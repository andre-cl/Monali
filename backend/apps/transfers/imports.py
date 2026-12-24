"""Importación del paquete Monali (fase 12c). Solo en una organización vacía.

El navegador abre el paquete con la frase y vuelve a envolver cada versión de cada llave de
expediente para quien importa. Aquí llegan la capa A (en claro, como la ve el servidor siempre) y
los sobres tal cual: se guardan byte a byte, con sus uid, para que los hashes y las firmas sigan
valiendo. Los autores de otra instancia pasan a ser usuarios históricos (inactivos, sin membresía)
con su pública de firma (`ImportedSigner`); quien exportó pasa a ser quien importa, salvo en lo
firmado, que se verifica con su llave de antes.

Orden: `POST ""` (capa A) -> `PUT adjuntos` -> `POST expedientes` (por páginas) -> `POST terminar`.
"""

import hashlib
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.http import Http404, HttpRequest
from django.utils import timezone
from django.utils.translation import gettext as _
from ninja import Router, Schema

from apps.accounts.models import User
from apps.assessments.models import Result
from apps.audit.services import record as audit
from apps.crypto import envelope as env
from apps.crypto import signing
from apps.crypto.envelope import CryptoError
from apps.crypto.keys import b64d, record_key_id
from apps.crypto.models import ImportedSigner
from apps.finance.models import Expense
from apps.orgs.models import Location, Organization, Room
from apps.orgs.permissions import DeniedError, requires
from apps.patients.models import Patient
from apps.patients.services import set_data
from apps.records.api import ENVELOPE_OVERHEAD, KeyIn, _store_key
from apps.records.models import (
    Attachment,
    Consent,
    Note,
    NoteAddendum,
    PatientTask,
    Record,
    RecordEntry,
    RecordPatient,
)
from apps.records.storage import storage
from apps.scheduling.models import Appointment, AppointmentType, Payment
from apps.templates_engine.models import Template, TemplateVersion
from apps.templates_engine.validation import ASSESSMENT, CONSENT, NOTE, TemplateError, parse_template
from apps.transfers.models import Import

router = Router(tags=["importaciones"])

_SCHEMAS = {Template.Kind.NOTA: NOTE, Template.Kind.PRUEBA: ASSESSMENT, Template.Kind.CONSENTIMIENTO: CONSENT}
_PATIENT_META = ("id", "alta", "ultima_atencion", "archivado", "ejemplo")


class TipoIn(Schema):
    id: int
    nombre: str
    duracion: int
    precio: Decimal
    color: str
    modalidad: AppointmentType.Modality
    activo: bool
    prueba: int | None = None
    reservable: bool = False


class CitaIn(Schema):
    uid: uuid.UUID
    terapeuta: int
    paciente: int
    tipo: int
    sala: int | None = None
    inicio: datetime
    fin: datetime
    estado: Appointment.Status
    confirmo_asistencia: datetime | None = None
    precio: Decimal | None = None


class PagoIn(Schema):
    uid: uuid.UUID
    numero: int
    monto: Decimal
    tipo: Payment.Kind
    metodo: Payment.Method
    pagado: datetime
    cita: uuid.UUID
    anulado_el: datetime | None = None


class GastoIn(Schema):
    uid: uuid.UUID
    concepto: str
    categoria: Expense.Category
    monto: Decimal
    fecha: date
    terapeuta: int | None = None
    sala: int | None = None
    mensual: bool = False
    hasta: date | None = None


class SalaIn(Schema):
    id: int
    nombre: str
    consultorio: str
    direccion: str = ""


class PersonaIn(Schema):
    id: int
    nombre: str
    cedula: str = ""
    firma_publica: str | None = None


class PlantillaIn(Schema):
    id: int
    plantilla: int
    clave: str
    tipo: Template.Kind
    version: int
    propia: bool
    fuente: str = ""


class CapaAIn(Schema):
    pacientes: list[dict[str, Any]]
    tipos: list[TipoIn]
    citas: list[CitaIn]
    pagos: list[PagoIn]
    gastos: list[GastoIn]
    salas: list[SalaIn]
    personas: list[PersonaIn]
    plantillas: list[PlantillaIn]
    yo: int


class ImportIn(Schema):
    capa_a: CapaAIn
    conteos: dict[str, int]


class LlaveIn(Schema):
    version: int
    copia_org: str | None = None
    entregas: dict[str, str]
    firmas: dict[str, str] = {}  # noqa: RUF012


class EntradaIn(Schema):
    seccion: str
    version: int
    sobre: str
    autor: int
    fecha: datetime


class AnexoIn(Schema):
    uid: uuid.UUID
    autor: int
    sobre: str
    fecha: datetime


class NotaIn(Schema):
    uid: uuid.UUID
    autor: int
    plantilla: int
    version_plantilla: int
    rev: int
    sobre: str
    con_alerta: bool
    firmada: bool
    fecha_firma: datetime | None = None
    sha256: str | None = None
    firma_autor: str | None = None
    creada: datetime
    actualizada: datetime
    anexos: list[AnexoIn] = []  # noqa: RUF012


class AdjuntoIn(Schema):
    uid: uuid.UUID
    meta: str
    tamano: int
    fecha: datetime
    nota: uuid.UUID | None = None
    anexo: uuid.UUID | None = None
    archivado: datetime | None = None
    autor: int
    firma: str | None = None


class PruebaIn(Schema):
    uid: uuid.UUID
    prueba: int
    version_prueba: int
    sobre: str
    con_alerta: bool
    origen: Result.Origin
    autor: int
    fecha: datetime
    adjunto: uuid.UUID | None = None
    cita: uuid.UUID | None = None


class ConsentimientoIn(Schema):
    uid: uuid.UUID
    tipo: Consent.Kind
    metodo: Consent.Method
    plantilla_version: int | None = None
    texto_sha256: str = ""
    sobre: str
    adjunto: uuid.UUID | None = None
    autor: int
    firmado: datetime
    revocado: datetime | None = None
    ip: str | None = None
    user_agent: str = ""


class TareaIn(Schema):
    uid: uuid.UUID
    autor: int
    paciente: int | None = None
    rev: int
    sobre: str
    fecha_limite: date | None = None
    estado: PatientTask.Status
    enviar_al_paciente: bool = False
    actualizada: datetime


class ExpedienteIn(Schema):
    uid: uuid.UUID
    pacientes: list[int]
    creado: datetime
    llaves: list[LlaveIn]
    historial: list[EntradaIn]
    notas: list[NotaIn]
    adjuntos: list[AdjuntoIn]
    pruebas: list[PruebaIn]
    consentimientos: list[ConsentimientoIn]
    tareas: list[TareaIn]


class ExpedientesIn(Schema):
    expedientes: list[ExpedienteIn]


def _altered(what: str) -> DeniedError:
    return DeniedError(
        422, "alterado", _("El paquete no cuadra (%(que)s): pudo haberse alterado.") % {"que": what}
    )


def _org(request: HttpRequest) -> Organization:
    org: Organization = request.membership.organization  # type: ignore[attr-defined]
    return org


def _mine(request: HttpRequest, uid: uuid.UUID, *, lock: bool = False) -> Import:
    found = Import.objects.select_for_update() if lock else Import.objects
    imp: Import | None = found.filter(uid=uid, requested_by=request.user).first()
    if imp is None:
        raise Http404
    if imp.finished_at is not None:
        raise DeniedError(409, "terminada", _("Esta importación ya terminó."))
    return imp


# --- 1. Capa A ---


def _historic(p: PersonaIn) -> User:
    """Un autor de la otra instancia: no entra (inactivo, sin contraseña) ni es miembro."""
    user = User.objects.create_user(
        f"importado-{uuid.uuid4().hex[:12]}@monali.invalid",
        None,
        full_name=p.nombre,
        professional_id=p.cedula,
        is_active=False,
    )
    if p.firma_publica:
        ImportedSigner.objects.create(user=user, sign_public_key=b64d(p.firma_publica))
    return user


def _templates(org: Organization, rows: list[PlantillaIn]) -> dict[str, int]:
    """id de versión del paquete -> id aquí; también "plantilla:versión" y "plantilla:<id>" (la plantilla)."""
    out: dict[str, int] = {}
    own: dict[int, Template] = {}
    for row in sorted(rows, key=lambda r: (r.plantilla, r.version)):
        if row.propia:
            template = own.get(row.plantilla)
            if template is None:
                if Template.objects.filter(organization__isnull=True, key=row.clave).exists():
                    raise _altered(_("plantilla %(clave)s") % {"clave": row.clave})
                template = own[row.plantilla] = Template.objects.create(
                    organization=org, key=row.clave, kind=row.tipo
                )
            try:
                definition = parse_template(row.fuente, _SCHEMAS[row.tipo])
            except TemplateError as exc:
                raise _altered(_("plantilla %(clave)s") % {"clave": row.clave}) from exc
            version = TemplateVersion.objects.create(
                template=template,
                version=row.version,
                source=row.fuente,
                definition=definition,
                sha256=hashlib.sha256(row.fuente.encode()).hexdigest(),
            )
        else:
            found = TemplateVersion.objects.filter(
                template__organization__isnull=True,
                template__key=row.clave,
                template__kind=row.tipo,
                version=row.version,
            ).first()
            if found is None:  # una incluida que esta instalación no trae (otra versión de Monali)
                continue
            version = found
        out[str(row.id)] = version.pk
        out[f"{row.plantilla}:{row.version}"] = version.pk
        out[f"plantilla:{row.plantilla}"] = version.template_id
    return out


@router.post("")
@requires("importar")
def start(request: HttpRequest, body: ImportIn) -> dict[str, Any]:
    try:
        return _start(request, body)
    except IntegrityError as exc:  # un uid repetido dentro del paquete
        raise _altered(_("uid repetido")) from exc


def _start(request: HttpRequest, body: ImportIn) -> dict[str, Any]:
    org, capa = _org(request), body.capa_a
    with transaction.atomic():
        Organization.objects.select_for_update().filter(pk=org.pk).first()  # dos importaciones a la vez
        if Patient.with_blocked.exists() or Record.objects.exists() or Import.objects.exists():
            raise DeniedError(
                409, "no_vacia", _("Solo se importa en una organización vacía: sin pacientes ni expedientes.")
            )
        # Lo de la agenda de quien exportó queda a nombre de quien importa; los demás, históricos.
        historic = {p.id: _historic(p) for p in capa.personas}
        agenda = {pid: (request.user if pid == capa.yo else u) for pid, u in historic.items()}

        def person(pid: int | None) -> Any:
            if pid is None:
                return None
            if pid not in agenda:
                raise _altered(_("persona %(id)s") % {"id": pid})
            return agenda[pid]

        templates = _templates(org, capa.plantillas)
        locations: dict[tuple[str, str], Location] = {}
        rooms: dict[int, Room] = {}
        for s in capa.salas:
            place = (s.consultorio, s.direccion)
            if place not in locations:
                locations[place] = Location.objects.create(
                    organization=org, name=s.consultorio, address=s.direccion
                )
            rooms[s.id] = Room.objects.create(organization=org, location=locations[place], name=s.nombre)
        types: dict[int, AppointmentType] = {}
        for t in capa.tipos:
            assessment = templates.get(f"plantilla:{t.prueba}") if t.prueba else None
            types[t.id] = AppointmentType.objects.create(
                organization=org,
                name=t.nombre,
                duration_minutes=t.duracion,
                price=t.precio,
                color=t.color,
                modality=t.modalidad,
                active=t.activo,
                assessment_id=assessment,
                online_booking=t.reservable,
            )
        patients: dict[int, Patient] = {}
        for row in capa.pacientes:
            p = Patient(
                organization=org,
                created_at=row["alta"],
                last_attended_at=row.get("ultima_atencion"),
                archived_at=row.get("archivado"),
                is_example=bool(row.get("ejemplo")),
            )
            set_data(p, {k: v for k, v in row.items() if k not in _PATIENT_META})
            p.save()
            patients[int(row["id"])] = p
        appointments: dict[uuid.UUID, Appointment] = {}
        try:
            for c in capa.citas:
                appointments[c.uid] = Appointment.objects.create(
                    organization=org,
                    uid=c.uid,
                    therapist=person(c.terapeuta),
                    patient=patients[c.paciente],
                    type=types[c.tipo],
                    room=rooms[c.sala] if c.sala is not None else None,
                    start=c.inicio,
                    end=c.fin,
                    status=c.estado,
                    created_by=request.user,
                    patient_confirmed_at=c.confirmo_asistencia,
                    price=c.precio,
                )
            for pago in capa.pagos:
                Payment.objects.create(
                    organization=org,
                    uid=pago.uid,
                    appointment=appointments[pago.cita],
                    number=pago.numero,
                    amount=pago.monto,
                    kind=pago.tipo,
                    method=pago.metodo,
                    paid_at=pago.pagado,
                    created_by=request.user,
                    voided_at=pago.anulado_el,
                    voided_by=request.user if pago.anulado_el else None,
                )
            for g in capa.gastos:
                Expense.objects.create(
                    organization=org,
                    uid=g.uid,
                    concept=g.concepto,
                    category=g.categoria,
                    amount=g.monto,
                    date=g.fecha,
                    therapist=person(g.terapeuta),
                    room=rooms[g.sala] if g.sala is not None else None,
                    monthly=g.mensual,
                    until=g.hasta,
                    created_by=request.user,
                )
        except KeyError as exc:  # una cita a un paciente, tipo o sala que no viene
            raise _altered(str(exc)) from exc
        imp = Import.objects.create(
            organization=org,
            requested_by=request.user,
            counts=body.conteos,
            maps={
                "pacientes": {str(k): p.pk for k, p in patients.items()},
                "agenda": {str(k): u.pk for k, u in agenda.items()},
                "firmantes": {str(k): u.pk for k, u in historic.items()},
                "plantillas": templates,
            },
        )
        counts = {"pacientes": len(patients), "citas": len(appointments), "personas": len(historic)}
        audit("importacion.empezar", request=request, data={"importacion": str(imp.uid), **counts})
    return {"uid": imp.uid}


# --- 2. Adjuntos (antes que su expediente: la firma de su nota los cubre) ---


def _path(org: Organization, record_uid: uuid.UUID, attachment_uid: uuid.UUID) -> str:
    return f"{org.pk}/{record_uid}/{attachment_uid}.bin"


@router.put("/{uid}/adjuntos/{record_uid}/{attachment_uid}")
@requires("importar")
def upload(
    request: HttpRequest, uid: uuid.UUID, record_uid: uuid.UUID, attachment_uid: uuid.UUID
) -> dict[str, Any]:
    """El sobre del contenido, en bruto. La fila se crea con su expediente, que lo verifica."""
    _mine(request, uid)
    if len(request.body) > settings.ADJUNTO_MAX_MB * 1024 * 1024 + ENVELOPE_OVERHEAD:
        raise DeniedError(413, "tamano", _("El adjunto pasa de %(mb)s MB.") % {"mb": settings.ADJUNTO_MAX_MB})
    path, files = _path(_org(request), record_uid, attachment_uid), storage()
    if files.exists(path) or Attachment.unscoped.filter(uid=attachment_uid).exists():
        raise DeniedError(409, "adjunto", _("Ese adjunto ya existe."))
    files.save(path, ContentFile(request.body))
    return {}


# --- 3. Expedientes ---


class _Page:
    """Lo que una página necesita de la importación: mapas y llaves públicas de los firmantes."""

    def __init__(self, request: HttpRequest, imp: Import) -> None:
        self.request, self.org, self.maps = request, _org(request), imp.maps
        self.signers = dict(
            ImportedSigner.objects.filter(user_id__in=imp.maps["firmantes"].values()).values_list(
                "user_id", "sign_public_key"
            )
        )

    def _id(self, kind: str, old: Any) -> int:
        try:
            return int(self.maps[kind][str(old)])
        except KeyError as exc:
            raise _altered(f"{kind} {old}") from exc

    def author(self, old: int) -> int:
        """Lo no firmado de quien exportó queda a nombre de quien importa."""
        return self._id("agenda", old)

    def signer(self, old: int) -> int:
        return self._id("firmantes", old)

    def patient(self, old: int) -> int:
        return self._id("pacientes", old)

    def template(self, key: str) -> int:
        return self._id("plantillas", key)

    def verify(
        self, signer_id: int, message: bytes, signature: str | None, *alternatives: bytes
    ) -> bytes | None:
        """Firma del paquete con la pública del autor original. Sin firma (datos de antes) pasa."""
        if signature is None:
            return None
        raw = b64d(signature)
        public = self.signers.get(signer_id)
        if public is None or not any(signing.verify(bytes(public), m, raw) for m in (message, *alternatives)):
            raise _altered(_("firma"))
        return raw


def _envelope(data: str, key_ids: set[str]) -> bytes:
    """Un sobre de este expediente: AEAD y cifrado con alguna de sus versiones de llave."""
    try:
        raw = b64d(data)
        parsed = env.parse(raw)
    except CryptoError as exc:
        raise _altered(_("sobre")) from exc
    if parsed.alg != env.ALG_AEAD or parsed.key_id not in key_ids:
        raise _altered(_("sobre"))
    return raw


def _attachment(page: _Page, record: Record, a: AdjuntoIn, key_ids: set[str], **parent: Any) -> None:
    path, files = _path(page.org, record.uid, a.uid), storage()
    if not files.exists(path):
        raise _altered(_("adjunto %(uid)s") % {"uid": a.uid})
    with files.open(path, "rb") as f:
        content = f.read()
    meta = _envelope(a.meta, key_ids)
    if len(content) != a.tamano or env.parse(content).key_id != env.parse(meta).key_id:
        raise _altered(_("adjunto %(uid)s") % {"uid": a.uid})
    note, addendum = parent.get("note"), parent.get("addendum")
    note_uid = note.uid if note else addendum.note.uid if addendum else None
    signer = page.signer(a.autor)
    message = signing.attachment_message(
        record.uid, note_uid, addendum.uid if addendum else None, a.uid, meta, content
    )
    Attachment.objects.create(
        organization=page.org,
        uid=a.uid,
        record=record,
        note=note,
        addendum=addendum,
        path=path,
        meta_env=meta,
        author_signature=page.verify(signer, message, a.firma),
        size=len(content),
        author_id=signer,
        created_at=a.fecha,
        archived_at=a.archivado,
    )


def _record(page: _Page, e: ExpedienteIn) -> None:
    request, org = page.request, page.org
    if not e.llaves or sorted(k.version for k in e.llaves) != list(range(1, len(e.llaves) + 1)):
        raise _altered(_("llaves"))
    for k in sorted(e.llaves, key=lambda k: k.version):
        _store_key(
            request, e.uid, KeyIn(copia_org=k.copia_org, entregas=k.entregas, firmas=k.firmas), k.version
        )
    key_ids = {record_key_id(e.uid, k.version) for k in e.llaves}
    record = Record.objects.create(organization=org, uid=e.uid, owner_id=request.user.pk, created_at=e.creado)
    RecordPatient.objects.bulk_create(
        RecordPatient(organization=org, record=record, patient_id=page.patient(p)) for p in e.pacientes
    )
    for h in e.historial:
        RecordEntry.objects.create(
            organization=org,
            record=record,
            section=h.seccion,
            version=h.version,
            env=_envelope(h.sobre, key_ids),
            author_id=page.author(h.autor),
            created_at=h.fecha,
        )
    # Notas sin firmar -> sus adjuntos -> la firma (el trigger no deja agregar adjuntos a una firmada).
    notes: dict[uuid.UUID, tuple[Note, NotaIn]] = {}
    for n in e.notas:
        notes[n.uid] = (
            Note.objects.create(
                organization=org,
                uid=n.uid,
                record=record,
                # Lo firmado se verifica con la llave de su autor original; un borrador pasa a quien importa.
                author_id=page.signer(n.autor) if n.firmada else page.author(n.autor),
                template_version_id=page.template(f"{n.plantilla}:{n.version_plantilla}"),
                rev=n.rev,
                env=_envelope(n.sobre, key_ids),
                has_alert=n.con_alerta,
                created_at=n.creada,
                updated_at=n.actualizada,
            ),
            n,
        )
    by_addendum: list[AdjuntoIn] = []
    for a in e.adjuntos:
        if a.anexo is not None:
            by_addendum.append(a)
        elif a.nota is None:
            _attachment(page, record, a, key_ids)
        elif a.nota in notes:  # los de borradores ajenos no vienen con su nota: no se importan
            _attachment(page, record, a, key_ids, note=notes[a.nota][0])
    for note, n in notes.values():
        if not n.firmada:
            continue
        envelope = bytes(note.env)
        attached = list(note.attachments.values_list("uid", "author_signature"))
        v2 = signing.note_message_v2(record.uid, note.uid, note.rev, envelope, attached)
        v1 = signing.note_message(record.uid, note.uid, note.rev, envelope)
        note.author_signature = page.verify(note.author_id, v2, n.firma_autor, v1)
        note.env_sha256 = hashlib.sha256(envelope).hexdigest()
        if n.sha256 and n.sha256 != note.env_sha256:
            raise _altered(_("nota %(uid)s") % {"uid": n.uid})
        note.signed_at = n.fecha_firma or n.actualizada
        note.save()
        addenda = {
            x.uid: NoteAddendum.objects.create(
                organization=org,
                uid=x.uid,
                note=note,
                env=_envelope(x.sobre, key_ids),
                author_id=page.author(x.autor),
                created_at=x.fecha,
            )
            for x in n.anexos
        }
        for a in by_addendum:
            if a.anexo in addenda:
                _attachment(page, record, a, key_ids, addendum=addenda[a.anexo])
    for x in e.pruebas:
        Result.objects.create(
            organization=org,
            uid=x.uid,
            record=record,
            template_version_id=page.template(f"{x.prueba}:{x.version_prueba}"),
            env=_envelope(x.sobre, key_ids),
            has_alert=x.con_alerta,
            origin=x.origen,
            author_id=page.author(x.autor),
            applied_at=x.fecha,
            attachment_uid=x.adjunto,
            appointment_uid=x.cita,
        )
    for c in e.consentimientos:
        Consent.objects.create(
            organization=org,
            uid=c.uid,
            record=record,
            kind=c.tipo,
            method=c.metodo,
            template_version_id=page.template(str(c.plantilla_version)) if c.plantilla_version else None,
            text_sha256=c.texto_sha256,
            env=_envelope(c.sobre, key_ids),
            attachment_uid=c.adjunto,
            author_id=page.author(c.autor),
            signed_at=c.firmado,
            revoked_at=c.revocado,
            ip=c.ip,
            user_agent=c.user_agent,
        )
    for t in e.tareas:
        PatientTask.objects.create(
            organization=org,
            uid=t.uid,
            record=record,
            patient_id=page.patient(t.paciente) if t.paciente is not None else None,
            author_id=page.author(t.autor),
            rev=t.rev,
            env=_envelope(t.sobre, key_ids),
            due_date=t.fecha_limite,
            status=t.estado,
            send_to_patient=t.enviar_al_paciente,
            updated_at=t.actualizada,
        )


@router.post("/{uid}/expedientes")
@requires("importar")
def records(request: HttpRequest, uid: uuid.UUID, body: ExpedientesIn) -> dict[str, Any]:
    """Una página de expedientes con sus llaves ya envueltas para quien importa. Todo o nada."""
    try:
        with transaction.atomic():
            imp = _mine(request, uid, lock=True)
            page = _Page(request, imp)
            for e in body.expedientes:
                _record(page, e)
            data = {"importacion": str(uid), "expedientes": [str(e.uid) for e in body.expedientes]}
            audit("importacion.expedientes", request=request, data=data)
    except IntegrityError as exc:  # un uid repetido dentro del paquete
        raise _altered(_("uid repetido")) from exc
    return {"expedientes": len(body.expedientes)}


@router.post("/{uid}/terminar")
@requires("importar")
def finish(request: HttpRequest, uid: uuid.UUID) -> dict[str, Any]:
    """Los conteos del manifiesto contra lo que quedó. La capa B ya la verificó cada página."""
    with transaction.atomic():
        imp = _mine(request, uid, lock=True)
        found = {
            "pacientes": Patient.with_blocked.count(),
            "citas": Appointment.objects.count(),
            "pagos": Payment.objects.count(),
            "gastos": Expense.objects.count(),
            "expedientes": Record.objects.count(),
        }
        expected = {k: imp.counts.get(k, 0) for k in found}
        if found != expected:
            raise DeniedError(
                422, "conteos", _("Faltan datos: el paquete no se importó completo."), {"esperados": expected}
            )
        imp.finished_at = timezone.now()
        imp.save(update_fields=["finished_at"])
        audit("importacion.terminar", request=request, data={"importacion": str(uid), **found})
    return found
