"""Agregados de finanzas y agenda (fase 11c). Solo capa A: montos, conteos y horas.

Nunca toca la capa B (datos del paciente, notas, diagnósticos): esos se agregan en el navegador.
Corre con la organización activa; quien llama decide qué terapeuta puede ver.
"""

import calendar
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from django.db.models import Count, Min, Q, QuerySet, Sum

from apps.finance.models import Expense
from apps.orgs.models import Membership, Organization
from apps.scheduling.models import Appointment, Payment
from apps.scheduling.services import THERAPIST_ROLES

S = Appointment.Status
ZERO = Decimal("0")


def monthly_hits(g: Expense, desde: date, hasta: date) -> int:
    """Veces que un gasto mensual cae en [desde, hasta): su día del mes, recortado a fin de mes,
    hasta `until` incluido."""
    hits, year, month = 0, g.date.year, g.date.month
    while True:
        when = date(year, month, min(g.date.day, calendar.monthrange(year, month)[1]))
        if when >= hasta or (g.until is not None and when > g.until):
            return hits
        hits += when >= desde
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)


def _money(x: Decimal) -> str:
    return f"{x:.2f}"


def _ingresos(citas: QuerySet[Appointment], start: datetime, end: datetime) -> tuple[Decimal, Decimal, int]:
    """Cobrado en el periodo (pagos y anticipos no anulados, por fecha de pago) y saldo pendiente de
    las citas completadas en el periodo (contra todos sus pagos, de cuando sean)."""
    cobrados = Payment.objects.filter(
        appointment__in=citas, voided_at__isnull=True, paid_at__gte=start, paid_at__lt=end
    ).aggregate(s=Sum("amount"))["s"]
    completadas = citas.filter(status=S.COMPLETADA, start__gte=start, start__lt=end).annotate(
        pagado=Sum("pagos__amount", filter=Q(pagos__voided_at__isnull=True))
    )
    saldos = [
        (c.price or ZERO) - (c.pagado or ZERO) for c in completadas
    ]  # completada ⇒ precio congelado (11a)
    return cobrados or ZERO, sum((s for s in saldos if s > 0), ZERO), len(saldos)


def _gastos(desde: date, hasta: date, terapeuta: int | None, consultorio: int | None) -> Decimal:
    found = Expense.objects.all()
    if terapeuta:
        found = found.filter(therapist_id=terapeuta)
    if consultorio:
        found = found.filter(room__location_id=consultorio)
    unicos = found.filter(monthly=False, date__gte=desde, date__lt=hasta).aggregate(s=Sum("amount"))["s"]
    mensuales = found.filter(monthly=True, date__lt=hasta).exclude(until__lt=desde)
    return (unicos or ZERO) + sum((g.amount * monthly_hits(g, desde, hasta) for g in mensuales), ZERO)


def summary(
    org: Organization,
    desde: date,
    hasta: date,
    *,
    terapeuta: int | None = None,
    consultorio: int | None = None,
    tipo: int | None = None,
    modalidad: str | None = None,
    por_terapeuta: bool = False,
) -> dict[str, Any]:
    tz = ZoneInfo(org.time_zone)
    start, end = datetime.combine(desde, time(), tz), datetime.combine(hasta, time(), tz)
    citas = _filtrar_citas(terapeuta, consultorio, tipo, modalidad)
    periodo = citas.filter(start__gte=start, start__lt=end)

    cobrados, pendientes, _n = _ingresos(citas, start, end)
    # Un gasto no tiene tipo ni modalidad: restarlos todos daría una utilidad falsa.
    gastos = None if tipo or modalidad else _gastos(desde, hasta, terapeuta, consultorio)

    por_estado = {s: 0 for s in S.values} | dict(
        periodo.values("status").annotate(n=Count("id")).values_list("status", "n")
    )
    debieron = por_estado[S.COMPLETADA] + por_estado[S.NO_ASISTIO]

    completadas = citas.filter(status=S.COMPLETADA)
    en_periodo = completadas.filter(start__gte=start, start__lt=end).values("patient")
    nuevos = (
        citas.exclude(status=S.CANCELADA)
        .values("patient")
        .annotate(primera=Min("start"))
        .filter(primera__gte=start, primera__lt=end)
        .count()
    )
    inactivos = (
        completadas.filter(start__lt=start)
        .exclude(patient__in=en_periodo)
        .values("patient")
        .distinct()
        .count()
    )

    horas: dict[int, float] = {}
    for sala, ini, fin in (
        periodo.exclude(status=S.CANCELADA).filter(room__isnull=False).values_list("room_id", "start", "end")
    ):
        horas[sala] = horas.get(sala, 0) + (fin - ini).total_seconds() / 3600

    out: dict[str, Any] = {
        "ingresos": {"cobrados": _money(cobrados), "pendientes": _money(pendientes)},
        "gastos": None if gastos is None else _money(gastos),
        "utilidad": None if gastos is None else _money(cobrados - gastos),  # base de caja: lo cobrado
        "citas": {
            "por_estado": por_estado,
            "tasa_no_asistio": round(por_estado[S.NO_ASISTIO] / debieron, 4) if debieron else None,
        },
        "pacientes": {"nuevos": nuevos, "activos": en_periodo.distinct().count(), "inactivos": inactivos},
        "ocupacion": [{"sala": s, "horas": round(h, 2)} for s, h in sorted(horas.items())],
    }
    if por_terapeuta:
        out["por_terapeuta"] = _por_terapeuta(citas, start, end)
    return out


def _filtrar_citas(
    terapeuta: int | None, consultorio: int | None, tipo: int | None, modalidad: str | None
) -> QuerySet[Appointment]:
    citas = Appointment.objects.filter(patient__blocked_at__isnull=True).order_by()
    if terapeuta:
        citas = citas.filter(therapist_id=terapeuta)
    if consultorio:
        citas = citas.filter(room__location_id=consultorio)
    if tipo:
        citas = citas.filter(type_id=tipo)
    if modalidad:
        citas = citas.filter(room__isnull=modalidad == "en_linea")  # la sala decide, también en «ambas»
    return citas


def _por_terapeuta(citas: QuerySet[Appointment], start: datetime, end: datetime) -> list[dict[str, Any]]:
    # Quien ya no es terapeuta pero tuvo citas o cobros en el periodo también va: así suma el total.
    movimiento = citas.filter(
        Q(start__gte=start, start__lt=end)
        | Q(pagos__voided_at__isnull=True, pagos__paid_at__gte=start, pagos__paid_at__lt=end)
    ).values_list("therapist_id", flat=True)
    actuales = Membership.objects.filter(role__in=THERAPIST_ROLES).values_list("user_id", flat=True)
    out = []
    for uid in sorted(set(actuales) | set(movimiento)):
        c, p, n = _ingresos(citas.filter(therapist_id=uid), start, end)
        out.append({"terapeuta": uid, "cobrados": _money(c), "pendientes": _money(p), "citas_completadas": n})
    return out
