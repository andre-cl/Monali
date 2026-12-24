"""Pacientes (capa A). Toda acción queda en la bitácora, sin datos personales en ella."""

import random
from datetime import date
from typing import Annotated, Any, Literal

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import F, QuerySet
from django.http import Http404, HttpRequest
from django.utils import timezone
from django.utils.translation import gettext as _
from ninja import Field, Router, Schema

from apps.audit.services import record
from apps.core_country import get_country_pack
from apps.orgs.permissions import DeniedError, can, requires
from apps.patients.models import Patient
from apps.patients.services import fold, get_data, matches, possible_duplicates, set_block_reason, set_data
from apps.records.api import my_records

router = Router(tags=["pacientes"])
# Telegram no va: lo controla la invitación (el paciente se suscribe o no).
AvisoCanal = Literal["email", "whatsapp"]


class PatientIn(Schema):
    nombres: str
    apellidos: str
    fecha_nacimiento: date | None = None
    sexo: str = ""
    telefono: str = ""
    email: str = ""
    domicilio: str = ""
    liga: str = ""  # enlace fijo de sus sesiones en línea; vacío si no tiene
    pais: dict[str, str] = {}  # campos del paquete de país, p. ej. {"curp": "..."}  # noqa: RUF012
    avisos_off: list[AvisoCanal] = []  # canales por los que el paciente no quiere avisos  # noqa: RUF012
    forzar: bool = False  # crear aunque se parezca a alguien que ya está


class PatientPatch(Schema):
    nombres: str | None = None
    apellidos: str | None = None
    fecha_nacimiento: date | None = None
    sexo: str | None = None
    telefono: str | None = None
    email: str | None = None
    domicilio: str | None = None
    liga: str | None = None
    pais: dict[str, str] | None = None
    avisos_off: list[AvisoCanal] | None = None


class BlockIn(Schema):
    motivo: str = ""


def _clean_pais(extra: dict[str, Any]) -> dict[str, Any]:
    """Campos del paquete de país: rechaza los desconocidos y normaliza los demás."""
    fields = get_country_pack().patient_fields
    unknown = set(extra) - set(fields)
    if unknown:
        raise DeniedError(
            400, "datos", _("Campos de país desconocidos: %(campos)s") % {"campos": ", ".join(unknown)}
        )
    try:
        return {name: fields[name](value) for name, value in extra.items() if value}
    except ValueError as exc:
        raise DeniedError(400, "datos", str(exc)) from exc


def _clean_email(value: str | None) -> str:
    email = (value or "").strip().lower()
    if email:
        try:
            validate_email(email)
        except ValidationError as exc:
            raise DeniedError(400, "datos", _("El correo no es válido.")) from exc
    return email


def clean_patient(data: dict[str, Any]) -> dict[str, Any]:
    """Valida nombres y los campos del país; devuelve lo que se guarda."""
    if not str(data.get("nombres", "")).strip() or not str(data.get("apellidos", "")).strip():
        raise DeniedError(400, "datos", _("Nombres y apellidos son obligatorios."))
    data["pais"] = _clean_pais(data.get("pais") or {})
    if isinstance(data.get("fecha_nacimiento"), date):
        data["fecha_nacimiento"] = data["fecha_nacimiento"].isoformat()
    data["liga"] = (data.get("liga") or "").strip()
    if data["liga"] and not data["liga"].startswith("https://"):
        raise DeniedError(400, "datos", _("El enlace fijo debe empezar con https://."))
    data["email"] = _clean_email(data.get("email"))
    return data


def _out(patient: Patient, data: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "id": patient.pk,
        **(data if data is not None else get_data(patient)),
        "alta": patient.created_at,
        "ultima_atencion": patient.last_attended_at,
        "archivado": patient.archived_at,
        "ejemplo": patient.is_example,
    }


def _get(request: HttpRequest, patient_id: int) -> Patient:
    """El paciente si es visible. Un bloqueado responde igual que uno que no existe, y el
    intento queda en la bitácora (lo pide la puerta de salida de la fase 3)."""
    patient: Patient | None = Patient.with_blocked.filter(pk=patient_id).first()
    if patient is not None and patient.blocked_at is not None:
        record("pacientes.acceso_bloqueado", request=request, obj=patient)
        patient = None
    if patient is None:
        raise Http404
    return patient


def _visibles(request: HttpRequest, archivados: bool, compartidos: bool) -> QuerySet[Patient]:
    patients = Patient.objects.filter(archived_at__isnull=not archivados)
    if compartidos:
        shared = my_records(request).exclude(owner_id=request.user.pk)
        patients = patients.filter(record_links__record__in=shared).distinct()
    return patients


@router.get("")
@requires("pacientes.ver")
def list_patients(
    request: HttpRequest,
    q: str = "",
    archivados: bool = False,
    ejemplo: bool = False,  # solo el paciente de ejemplo: el recorrido lo busca aunque haya reales
    compartidos: bool = False,  # con expedientes de otros que me compartieron
    limite: Annotated[int | None, Field(ge=1, le=200)] = None,  # sin límite: todos (importar archivos)
) -> list[dict[str, Any]]:
    """Por orden de alta. Sin búsqueda descifra solo los primeros; con búsqueda, hasta llenar el límite."""
    # shortcut: la búsqueda descifra hasta llenar la página; si no hay suficientes coincidencias,
    # recorre a todos (5,000 en ~0.15 s). Con >20k o si la Pi no llega, índice ciego HMAC por palabra.
    patients = _visibles(request, archivados, compartidos).order_by("id")
    if ejemplo:
        patients = patients.filter(is_example=True)
    if limite and not q:
        patients = patients[:limite]
    found = []
    for patient in patients.iterator(chunk_size=500):
        data = get_data(patient)
        if not q or matches(data, q):
            found.append(_out(patient, data))
            if len(found) == limite:
                break
    record(
        "pacientes.listar",
        request=request,
        data={"resultados": len(found), "busqueda": bool(q), "compartidos": compartidos},
    )
    return found


_FECHAS = {"alta": "created_at", "ultima": "last_attended_at"}


@router.get("/pagina")
@requires("pacientes.ver")
def page_patients(
    request: HttpRequest,
    q: str = "",
    archivados: bool = False,
    compartidos: bool = False,
    pagina: Annotated[int, Field(ge=1, le=2**31 - 1)] = 1,
    por_pagina: Annotated[int, Field(ge=1, le=100)] = 10,
    orden: Literal["nombre", "-nombre", "alta", "-alta", "ultima", "-ultima"] = "nombre",
) -> dict[str, Any]:
    """La lista de Pacientes: una página numerada, ordenada por nombre o por fecha."""
    patients = _visibles(request, archivados, compartidos)
    start = (pagina - 1) * por_pagina
    desc = orden.startswith("-")
    key = orden.lstrip("-")
    if key in _FECHAS and not q:
        # Por fecha ordena la base: solo se descifra la página.
        column = F(_FECHAS[key])
        ordered = patients.order_by(
            column.desc(nulls_last=True) if desc else column.asc(nulls_last=True), "-id" if desc else "id"
        )
        total = ordered.count()
        rows = [_out(p) for p in ordered[start : start + por_pagina]]
    else:
        # shortcut: el nombre va cifrado, así que ordenar o buscar descifra a todos (5,000 en ~0.15 s).
        # Con >20k o si la Pi no llega, índice ciego HMAC por palabra y orden por inicial.
        decrypted = [(p, get_data(p)) for p in patients.order_by("id").iterator(chunk_size=500)]
        found = [(p, d) for p, d in decrypted if not q or matches(d, q)]
        if key == "nombre":
            found.sort(
                key=lambda pd: fold(f"{pd[1].get('nombres', '')} {pd[1].get('apellidos', '')}"), reverse=desc
            )
        else:
            # Sin fecha (nunca atendido) va al final en los dos sentidos.
            dated = sorted(
                (pd for pd in found if getattr(pd[0], _FECHAS[key])),
                key=lambda pd: getattr(pd[0], _FECHAS[key]),
                reverse=desc,
            )
            found = dated + [pd for pd in found if not getattr(pd[0], _FECHAS[key])]
        total = len(found)
        rows = [_out(p, d) for p, d in found[start : start + por_pagina]]
    record(
        "pacientes.listar",
        request=request,
        data={"resultados": len(rows), "busqueda": bool(q), "compartidos": compartidos},
    )
    return {"total": total, "pacientes": rows}


@router.post("")
@requires("pacientes.editar")
def create_patient(request: HttpRequest, body: PatientIn) -> dict[str, Any]:
    data = clean_patient(body.dict(exclude={"forzar"}))
    found = [] if body.forzar else possible_duplicates(data)
    if found:
        record("pacientes.posible_duplicado", request=request, data={"coincidencias": len(found)})
        matches_out = [
            {
                "id": p.pk,
                "nombres": d["nombres"],
                "apellidos": d["apellidos"],
                "fecha_nacimiento": d.get("fecha_nacimiento"),
                "archivado": p.archived_at,
            }
            for p, d in found
        ]
        msg = _("Ya hay pacientes que podrían ser la misma persona.")
        raise DeniedError(409, "duplicado", msg, extra={"coincidencias": matches_out})
    patient = Patient(organization=request.membership.organization)  # type: ignore[attr-defined]
    set_data(patient, data)
    patient.save()
    record("pacientes.alta", request=request, obj=patient)
    return _out(patient, data)


@router.post("/ejemplo")
@requires("pacientes.editar")
def create_example(request: HttpRequest) -> dict[str, Any]:
    """Paciente sintético del recorrido guiado. Uno por organización: si ya existe, lo devuelve."""
    patient = Patient.objects.filter(is_example=True).first()
    if patient is not None:
        return _out(patient)
    rng = random.Random()  # noqa: S311  # nosec B311  # datos falsos, no criptografía
    data = {
        "nombres": _("Paciente"),
        "apellidos": _("de ejemplo"),
        "pais": get_country_pack().fake_patient_fields(rng),
    }
    patient = Patient(organization=request.membership.organization, is_example=True)  # type: ignore[attr-defined]
    set_data(patient, data)
    patient.save()
    record("pacientes.ejemplo_alta", request=request, obj=patient)
    return _out(patient, data)


@router.delete("/ejemplo")
@requires("pacientes.editar")
def delete_example(request: HttpRequest) -> dict[str, Any]:
    """Termina el recorrido. Borrar es seguro porque es sintético; sus expedientes, notas firmadas
    y anexos caen con él (apps/records/signals.py marca blocked_at antes, como en ARCO).

    La recepcionista también hace el recorrido, pero si el ejemplo ya tiene expediente clínico
    borrarlo es tocar la capa clínica: hace falta expedientes.editar (por si alguien practicó con
    datos reales)."""
    examples = Patient.with_blocked.filter(is_example=True)
    role = request.membership.role  # type: ignore[attr-defined]
    if not can(role, "expedientes.editar") and examples.filter(record_links__isnull=False).exists():
        raise DeniedError(
            403, "permiso", _("El paciente de ejemplo ya tiene expediente; pide a su terapeuta que lo borre.")
        )
    with transaction.atomic():
        for patient in examples:
            record("pacientes.ejemplo_baja", request=request, obj=patient)
            patient.delete()
    return {}


@router.get("/{patient_id}")
@requires("pacientes.ver")
def get_patient(request: HttpRequest, patient_id: int) -> dict[str, Any]:
    patient = _get(request, patient_id)
    record("pacientes.ver", request=request, obj=patient)
    return _out(patient)


@router.patch("/{patient_id}")
@requires("pacientes.editar")
def update_patient(request: HttpRequest, patient_id: int, body: PatientPatch) -> dict[str, Any]:
    patient = _get(request, patient_id)
    if patient.archived_at is not None:
        raise DeniedError(409, "archivado", _("Desarchiva al paciente antes de editarlo."))
    changes = body.dict(exclude_unset=True)
    data = clean_patient({**get_data(patient), **changes})
    set_data(patient, data)
    patient.save(update_fields=["data_env"])
    record("pacientes.editar", request=request, obj=patient, data={"campos": sorted(changes)})
    return _out(patient, data)


@router.post("/{patient_id}/archivar")
@requires("pacientes.archivar")
def archive(request: HttpRequest, patient_id: int) -> dict[str, Any]:
    """Archivar en lugar de borrar: el expediente se conserva (NOM-004)."""
    patient = _get(request, patient_id)
    patient.archived_at = timezone.now()
    patient.save(update_fields=["archived_at"])
    record("pacientes.archivar", request=request, obj=patient)
    return _out(patient)


@router.post("/{patient_id}/desarchivar")
@requires("pacientes.archivar")
def unarchive(request: HttpRequest, patient_id: int) -> dict[str, Any]:
    patient = _get(request, patient_id)
    patient.archived_at = None
    patient.save(update_fields=["archived_at"])
    record("pacientes.desarchivar", request=request, obj=patient)
    return _out(patient)


@router.post("/{patient_id}/bloquear")
@requires("pacientes.bloquear")
def block(request: HttpRequest, patient_id: int, body: BlockIn) -> dict[str, str]:
    """Solicitud ARCO de cancelación. Irreversible: desde aquí nadie lo ve, y
    monali_suprimir_vencidos lo borra cuando vence el plazo de conservación."""
    patient = _get(request, patient_id)
    patient.blocked_at = timezone.now()
    set_block_reason(patient, body.motivo)
    patient.save(update_fields=["blocked_at", "block_reason_env"])
    record("pacientes.bloqueo", request=request, obj=patient)
    return {}
