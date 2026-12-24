"""/api/finanzas: gastos del consultorio (fase 11b) y agregados (fase 11c).

Admin y auditor ven todos los gastos; el terapeuta, solo los suyos (y los registra a su
nombre). El auditor solo lee. La recepcionista registra pagos en la agenda, no gastos.
"""

import uuid
from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal

from django.http import Http404, HttpRequest, HttpResponse
from django.utils.translation import gettext as _
from ninja import Router, Schema
from pydantic import Field

from apps.audit.services import record
from apps.core_country import get_country_pack
from apps.finance.models import Expense
from apps.finance.summary import summary
from apps.orgs.models import Membership, Organization, Role, Room
from apps.orgs.permissions import DeniedError, can, requires
from apps.scheduling.services import THERAPIST_ROLES

router = Router(tags=["finanzas"])


class ExpenseIn(Schema):
    concepto: str = Field(min_length=1, max_length=200)
    categoria: Expense.Category
    monto: Decimal = Field(gt=0, max_digits=10, decimal_places=2)
    fecha: date
    terapeuta: int | None = None
    sala: int | None = None
    mensual: bool = False
    hasta: date | None = None


class ExpensePatch(Schema):
    concepto: str | None = Field(None, min_length=1, max_length=200)
    categoria: Expense.Category | None = None
    monto: Decimal | None = Field(None, gt=0, max_digits=10, decimal_places=2)
    fecha: date | None = None
    terapeuta: int | None = None
    sala: int | None = None
    mensual: bool | None = None
    hasta: date | None = None


# Nombre en la API → campo del modelo.
FIELDS = {
    "concepto": "concept",
    "categoria": "category",
    "monto": "amount",
    "fecha": "date",
    "mensual": "monthly",
    "hasta": "until",
}


def _is_therapist(request: HttpRequest) -> bool:
    return request.membership.role == Role.TERAPEUTA  # type: ignore[attr-defined, no-any-return]


def _visible(request: HttpRequest) -> Any:
    found = Expense.objects.order_by("date", "id")
    return found.filter(therapist=request.user) if _is_therapist(request) else found


def _get(request: HttpRequest, uid: uuid.UUID) -> Expense:
    gasto: Expense | None = _visible(request).filter(uid=uid).first()
    if gasto is None:
        raise Http404
    return gasto


def _room(sala: int | None) -> Room | None:
    """La sala del gasto; el manager ya filtra por organización, así que no hallarla es error."""
    if sala is None:
        return None
    room: Room | None = Room.objects.filter(pk=sala).first()
    if room is None:
        raise DeniedError(400, "sala", _("Esa sala no es de esta organización."))
    return room


def _check_therapist(user_id: int | None) -> None:
    found = Membership.objects.filter(user_id=user_id, role__in=THERAPIST_ROLES)
    if user_id is not None and not found.exists():
        raise DeniedError(400, "terapeuta", _("Esa persona no atiende en esta organización."))


def _apply(request: HttpRequest, gasto: Expense, changes: dict[str, Any]) -> None:
    """Copia los cambios al gasto y revisa lo que el esquema no puede: sala, terapeuta y fechas."""
    for name, field in FIELDS.items():
        if name in changes and (changes[name] is not None or name == "hasta"):  # solo `hasta` se vacía
            setattr(gasto, field, changes[name])
    if "sala" in changes:
        gasto.room = _room(changes["sala"])
    if _is_therapist(request):
        gasto.therapist = request.user  # type: ignore[assignment]  # el terapeuta registra solo lo suyo
    elif "terapeuta" in changes:
        _check_therapist(changes["terapeuta"])
        gasto.therapist_id = changes["terapeuta"]
    if gasto.until is not None and gasto.until < gasto.date:
        raise DeniedError(400, "hasta", _("La recurrencia debe terminar después de la fecha del gasto."))


def _out(g: Expense) -> dict[str, Any]:
    return {
        "uid": g.uid,
        "concepto": g.concept,
        "categoria": g.category,
        "monto": f"{g.amount:.2f}",
        "fecha": g.date,
        "terapeuta": g.therapist_id,
        "sala": g.room_id,
        "mensual": g.monthly,
        "hasta": g.until,
    }


def _audit(g: Expense) -> dict[str, Any]:
    """Lo que va a la bitácora: sin el concepto, que es texto libre."""
    return {"categoria": g.category, "monto": f"{g.amount:.2f}", "mensual": g.monthly}


@router.get("/gastos")
@requires("finanzas.ver")
def list_expenses(request: HttpRequest, desde: date, hasta: date) -> dict[str, Any]:
    """Gastos con fecha en [desde, hasta), más los mensuales que siguen vigentes en ese periodo."""
    if hasta <= desde:
        raise DeniedError(400, "rango", _("La fecha final debe ser posterior a la inicial."))
    found = _visible(request)
    unicos = found.filter(monthly=False, date__gte=desde, date__lt=hasta)
    mensuales = found.filter(monthly=True, date__lt=hasta).exclude(until__lt=desde)
    gastos = [_out(g) for g in (unicos | mensuales)]
    record("gasto.listar", request=request, data={"gastos": len(gastos)})
    return {"moneda": get_country_pack().currency, "gastos": gastos}


@router.post("/gastos")
@requires("finanzas.gastos")
def create_expense(request: HttpRequest, body: ExpenseIn) -> dict[str, Any]:
    gasto = Expense(organization=request.membership.organization, created_by=request.user)  # type: ignore[attr-defined, misc]
    _apply(request, gasto, body.dict())
    gasto.save()
    record("gasto.alta", request=request, obj=gasto, data=_audit(gasto))
    return _out(gasto)


@router.patch("/gastos/{uid}")
@requires("finanzas.gastos")
def update_expense(request: HttpRequest, uid: uuid.UUID, body: ExpensePatch) -> dict[str, Any]:
    gasto = _get(request, uid)
    changes = body.dict(exclude_unset=True)
    _apply(request, gasto, changes)
    gasto.save()
    record("gasto.editar", request=request, obj=gasto, data={"campos": sorted(changes), **_audit(gasto)})
    return _out(gasto)


@router.delete("/gastos/{uid}")
@requires("finanzas.gastos")
def delete_expense(request: HttpRequest, uid: uuid.UUID) -> HttpResponse:
    gasto = _get(request, uid)
    record("gasto.borrar", request=request, obj=gasto, data=_audit(gasto))
    gasto.delete()
    return HttpResponse(status=204)


@router.get("/resumen")
@requires("finanzas.ver")
def get_summary(
    request: HttpRequest,
    desde: date,
    hasta: date,
    terapeuta: int | None = None,
    consultorio: int | None = None,
    tipo: int | None = None,
    modalidad: Literal["presencial", "en_linea"] | None = None,
) -> dict[str, Any]:
    """Ingresos, gastos, citas, pacientes y ocupación del periodo [desde, hasta), en fechas locales."""
    if hasta <= desde:
        raise DeniedError(400, "rango", _("La fecha final debe ser posterior a la inicial."))
    org: Organization = request.membership.organization  # type: ignore[attr-defined]
    if _is_therapist(request):
        terapeuta = request.user.pk  # el terapeuta solo ve lo suyo, pida lo que pida
    filtros: dict[str, Any] = {
        "terapeuta": terapeuta,
        "consultorio": consultorio,
        "tipo": tipo,
        "modalidad": modalidad,
    }
    # Comparar terapeutas es del admin, y solo tiene sentido con varios usuarios.
    comparar = can(request.membership.role, "finanzas.comparar") and org.mode == Organization.Mode.MULTI  # type: ignore[attr-defined]
    out = summary(org, desde, hasta, **filtros, por_terapeuta=comparar)
    record("finanzas.resumen", request=request, data={"desde": str(desde), "hasta": str(hasta), **filtros})
    return {"moneda": get_country_pack().currency, **out}


def _mes(mes: str, delta: int) -> date:
    """1º del mes 'AAAA-MM' movido `delta` meses."""
    n = int(mes[:4]) * 12 + int(mes[5:]) - 1 + delta
    return date(n // 12, n % 12 + 1, 1)


@router.get("/serie")
@requires("finanzas.ver")
def get_series(
    request: HttpRequest,
    hasta: Annotated[str, Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")],
    meses: Annotated[int, Field(ge=1, le=24)] = 12,
) -> dict[str, Any]:
    """Dinero y citas de los `meses` meses que terminan en `hasta` (incluido), para las gráficas."""
    org: Organization = request.membership.organization  # type: ignore[attr-defined]
    terapeuta = request.user.pk if _is_therapist(request) else None
    serie = []
    # shortcut: un summary() por mes (~10 consultas cada uno); si una clínica grande lo nota, GROUP BY mes.
    for i in range(1 - meses, 1):
        desde = _mes(hasta, i)
        r = summary(org, desde, _mes(hasta, i + 1), terapeuta=terapeuta)
        serie.append(
            {
                "mes": desde.strftime("%Y-%m"),
                "cobrados": r["ingresos"]["cobrados"],
                "gastos": r["gastos"],
                "utilidad": r["utilidad"],
                "completadas": r["citas"]["por_estado"]["completada"],
                "no_asistio": r["citas"]["por_estado"]["no_asistio"],
            }
        )
    record("finanzas.serie", request=request, data={"hasta": hasta, "meses": meses})
    return {"moneda": get_country_pack().currency, "meses": serie}
