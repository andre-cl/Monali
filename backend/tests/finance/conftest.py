"""Datos de finanzas compartidos: noviembre de 2026 con dos terapeutas (fase 11c y 11f)."""

import itertools
from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import pytest

from apps.accounts.models import User
from apps.finance.models import Expense
from apps.orgs.models import Organization
from apps.scheduling.models import Appointment, Payment
from apps.scheduling.services import book
from tests.scheduling.conftest import TZ, Agenda, book_kwargs, local, make_agenda

S = Appointment.Status
_numbers = itertools.count(1)


def _pago(cita: Appointment, monto: str, cuando: datetime, anulado: bool = False) -> None:
    Payment.unscoped.create(
        organization=cita.organization,
        appointment=cita,
        number=next(_numbers),
        amount=Decimal(monto),
        kind=Payment.Kind.PAGO,
        method=Payment.Method.EFECTIVO,
        paid_at=cuando,
        created_by=cita.created_by,
        voided_at=cuando if anulado else None,
    )


@pytest.fixture
def clinica(make_org: Callable[..., Organization], make_member: Callable[..., User]) -> Agenda:
    """Noviembre de 2026 con dos terapeutas. Las cuentas a mano están en cada prueba."""
    a = make_agenda(make_org(mode=Organization.Mode.MULTI), make_member)
    t0, t1 = a.therapists
    ana, beto, caro, dani = a.patient, a.make_patient("Beto"), a.make_patient("Caro"), a.make_patient("Dani")

    def cita(**kw: Any) -> Appointment:
        return book(a.org, **book_kwargs(a, **kw))

    c1 = cita(patient=ana, start=local(0, 10), status=S.COMPLETADA)  # 800
    _pago(c1, "500", local(0, 11))
    _pago(c1, "100", local(0, 11), anulado=True)
    c2 = cita(patient=beto, start=local(1, 10), status=S.COMPLETADA)  # 800
    _pago(c2, "200", datetime(2026, 10, 20, 12, tzinfo=TZ))  # anticipo de octubre: no cuenta en noviembre
    _pago(c2, "600", local(1, 11))
    cita(patient=ana, start=local(2, 10), status=S.NO_ASISTIO)
    c4 = cita(therapist=t1, patient=caro, type=a.online, room=None, start=local(0, 11), status=S.COMPLETADA)
    _pago(c4, "700", local(0, 12))
    cita(therapist=t1, patient=dani, room=a.rooms[1], start=local(3, 12), status=S.CANCELADA)
    cita(therapist=t1, patient=caro, room=a.rooms[1], start=local(4, 10), status=S.CONFIRMADA)
    cita(patient=dani, start=datetime(2026, 10, 5, 10, tzinfo=TZ), status=S.COMPLETADA)

    def gasto(monto: str, fecha: date, **kw: Any) -> None:
        Expense.unscoped.create(
            organization=a.org,
            concept="Gasto sintético",
            category=Expense.Category.OTRO,
            amount=Decimal(monto),
            date=fecha,
            created_by=a.admin,
            **kw,
        )

    gasto("6500", date(2026, 9, 15), monthly=True)  # renta: cae una vez en noviembre
    gasto("450", date(2026, 11, 10), therapist=t0, room=a.rooms[0])
    gasto("300", date(2026, 10, 30))  # fuera del periodo
    return a


def keys(value: Any) -> set[str]:
    """Todas las llaves de un JSON, a cualquier profundidad (escaneo de capa B)."""
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in keys(v)}
    if isinstance(value, list):
        return {k for v in value for k in keys(v)}
    return set()
