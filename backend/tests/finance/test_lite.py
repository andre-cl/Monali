"""Las cuentas que Monali Lite debe dar iguales, al centavo.

Los mismos datos sintéticos pasan por el código real de Monali (citas, pagos, recibos, gastos y resumen) y
su resultado queda en lite/nucleo/tests/muestras/finanzas.json, junto con los datos. `make lite-muestras` lo
vuelve a escribir; sin eso, esta prueba falla si Monali ya no da lo que dice la muestra.
"""

import json
import os
from collections.abc import Callable
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from django.test import Client

from apps.accounts.models import User
from apps.orgs.models import Organization
from apps.scheduling.models import Appointment, AppointmentType, Payment
from apps.scheduling.services import book, change
from tests.conftest import post
from tests.scheduling.conftest import make_agenda

pytestmark = pytest.mark.django_db

MUESTRA = Path(__file__).resolve().parents[3] / "lite" / "nucleo" / "tests" / "muestras" / "finanzas.json"


def _pago(monto: str, pagado: str, tipo: str = "pago", *, anulado: bool = False) -> dict[str, Any]:
    return {"monto": monto, "pagado": pagado, "tipo": tipo, "metodo": "efectivo", "anulado": anulado}


def _cita(paciente: int, tipo: int, inicio: str, estado: str, *pagos: dict[str, Any]) -> dict[str, Any]:
    return {"paciente": paciente, "tipo": tipo, "inicio": inicio, "estado": estado, "pagos": list(pagos)}


def _gasto(monto: str, fecha: str, *, mensual: bool = False, hasta: str | None = None) -> dict[str, Any]:
    return {"monto": monto, "fecha": fecha, "mensual": mensual, "hasta": hasta}


# Horas y fechas locales. Los precios cambian después de atender, y al final se bloquea a la tercera paciente.
ENTRADA: dict[str, Any] = {
    "pacientes": [
        {"nombre": "Ana", "bloqueado": False},
        {"nombre": "Beto", "bloqueado": False},
        {"nombre": "Caro", "bloqueado": True},
    ],
    "tipos": [
        {"nombre": "Sesión", "en_linea": False, "precio": "800.00", "despues": "950.50"},
        {"nombre": "En línea", "en_linea": True, "precio": "700.33", "despues": "1.00"},
        {"nombre": "Sin precio", "en_linea": True, "precio": "0.00", "despues": "0.00"},
    ],
    "citas": [
        # Anticipo del mes anterior y un pago parcial.
        _cita(
            0, 0, "2026-03-02T10:00", "completada",
            _pago("300.10", "2026-02-20T12:00:00", "anticipo"), _pago("200.00", "2026-03-02T11:00:00"),
        ),
        # Pagada completa, en dos partes.
        _cita(
            1, 0, "2026-03-03T10:00", "completada",
            _pago("500.00", "2026-03-03T11:00:00"), _pago("300.00", "2026-03-04T09:00:00"),
        ),
        # El pago completo se anuló.
        _cita(
            0, 1, "2026-03-04T10:00", "completada",
            _pago("700.33", "2026-03-04T11:00:00", anulado=True), _pago("0.01", "2026-03-04T11:05:00"),
        ),
        _cita(1, 0, "2026-03-05T10:00", "cancelada", _pago("150.25", "2026-03-01T18:00:00", "anticipo")),
        _cita(0, 0, "2026-03-06T10:00", "no_asistio", _pago("400.00", "2026-03-06T10:30:00")),
        _cita(0, 0, "2026-03-09T10:00", "confirmada", _pago("100.00", "2026-03-07T10:00:00", "anticipo")),
        # Los pagos de la medianoche, a los dos lados de cada borde del mes.
        _cita(
            1, 0, "2026-02-27T10:00", "completada",
            _pago("11.11", "2026-02-28T23:59:59"), _pago("22.22", "2026-03-01T00:00:00"),
        ),
        _cita(
            1, 0, "2026-04-06T10:00", "completada",
            _pago("33.33", "2026-03-31T23:59:59", "anticipo"), _pago("44.44", "2026-04-01T00:00:00"),
        ),
        # Las de quien se bloquea.
        _cita(2, 0, "2026-03-10T10:00", "completada", _pago("500.00", "2026-03-10T11:00:00")),
        _cita(2, 0, "2026-03-11T10:00", "confirmada", _pago("77.77", "2026-03-10T11:05:00", "anticipo")),
        # Sin precio: no debe nada.
        _cita(0, 2, "2026-03-12T10:00", "completada"),
        # Pagada de más: lo que sobra no baja lo que deben otras.
        _cita(0, 0, "2026-03-13T10:00", "completada", _pago("900.00", "2026-03-13T11:00:00")),
        # Pagada hasta el mes siguiente.
        _cita(1, 1, "2026-03-16T10:00", "completada", _pago("700.33", "2026-04-02T10:00:00")),
        _cita(1, 0, "2026-03-31T19:00", "completada"),
    ],
    "gastos": [
        _gasto("6500.55", "2026-01-31", mensual=True),  # el 31: cae el último de cada mes
        _gasto("120.10", "2026-02-15", mensual=True, hasta="2026-05-14"),
        _gasto("80.00", "2025-12-30", mensual=True),
        _gasto("9.99", "2026-03-31", mensual=True, hasta="2026-03-31"),
        _gasto("45.45", "2026-03-31"),
        _gasto("1.01", "2026-04-01"),
        _gasto("2.02", "2026-02-28"),
        _gasto("0.07", "2026-03-01"),
    ],
}  # fmt: skip
# [desde, hasta), como en Monali.
RANGOS = [
    ("2026-03-01", "2026-04-01"),
    ("2026-02-01", "2026-03-01"),
    ("2026-04-01", "2026-05-01"),
    ("2026-03-31", "2026-04-01"),
    ("2026-03-10", "2026-03-20"),
    ("2026-01-01", "2027-01-01"),
    ("2025-01-01", "2025-02-01"),
]


def _salida(org: Organization, make_member: Callable[..., User], login_as: Callable[[User], Client]) -> Any:
    tz = ZoneInfo(org.time_zone)
    a = make_agenda(org, make_member, therapists=1)
    admin = login_as(a.admin)
    pacientes = [a.make_patient(p["nombre"]) for p in ENTRADA["pacientes"]]
    tipos = [
        AppointmentType.unscoped.create(
            organization=org,
            name=t["nombre"],
            duration_minutes=50,
            price=Decimal(t["precio"]),
            color="#3366AA",
            modality="en_linea" if t["en_linea"] else "presencial",
        )
        for t in ENTRADA["tipos"]
    ]
    uids = []
    recibos = []
    for c in ENTRADA["citas"]:
        cita = book(
            org,
            therapist=a.therapists[0],
            patient=pacientes[c["paciente"]],
            type=tipos[c["tipo"]],
            room=None if ENTRADA["tipos"][c["tipo"]]["en_linea"] else a.rooms[0],
            start=datetime.fromisoformat(c["inicio"]).replace(tzinfo=tz),
            created_by=a.admin,
            status=Appointment.Status.CONFIRMADA,
        )
        uids.append(cita.uid)
        for p in c["pagos"]:
            res = post(
                admin, f"/api/agenda/citas/{cita.uid}/pagos", {k: p[k] for k in ("monto", "tipo", "metodo")}
            )
            assert res.status_code == 200, res.content
            uid = res.json()["uid"]
            # La API cobra siempre ahora; la muestra necesita pagos de otras fechas.
            Payment.unscoped.filter(uid=uid).update(
                paid_at=datetime.fromisoformat(p["pagado"]).replace(tzinfo=tz)
            )
            if p["anulado"]:
                assert post(admin, f"/api/agenda/pagos/{uid}/anular").status_code == 200
            recibos.append(post(admin, f"/api/agenda/pagos/{uid}/recibo").json())
        cita.refresh_from_db()
        if c["estado"] != "confirmada":
            change(cita, status=c["estado"])
    for tipo, t in zip(tipos, ENTRADA["tipos"], strict=True):
        tipo.price = Decimal(t["despues"])
        tipo.save()
    for g in ENTRADA["gastos"]:
        body = {"concepto": "Gasto sintético", "categoria": "otro", **g}
        assert post(admin, "/api/finanzas/gastos", body).status_code == 200
    for paciente, p in zip(pacientes, ENTRADA["pacientes"], strict=True):
        if p["bloqueado"]:
            url = f"/api/pacientes/{paciente.pk}/bloquear"
            assert post(admin, url, {"motivo": "Solicitud sintética"}).status_code == 200

    cuentas = []
    for uid in uids:
        res = admin.get(f"/api/agenda/citas/{uid}/pagos")
        cuentas.append(
            {k: res.json()[k] for k in ("precio", "pagado", "saldo")} if res.status_code == 200 else None
        )
    rangos = []
    for desde, hasta in RANGOS:
        r = admin.get("/api/finanzas/resumen", {"desde": desde, "hasta": hasta}).json()
        rangos.append(
            {
                "desde": desde,
                "hasta": hasta,
                "cobrado": r["ingresos"]["cobrados"],
                "pendiente": r["ingresos"]["pendientes"],
                "gastos": r["gastos"],
                "utilidad": r["utilidad"],
            }
        )
    return {"cuentas": cuentas, "recibos": recibos, "rangos": rangos}


def test_las_cuentas_que_monali_lite_debe_dar_iguales(
    make_org: Callable[..., Organization],
    make_member: Callable[..., User],
    login_as: Callable[[User], Client],
) -> None:
    # Tijuana adelanta el reloj el 8 de marzo de 2026: el mes empieza y termina con distinto horario.
    zonas = {
        zona: _salida(make_org(time_zone=zona), make_member, login_as)
        for zona in ("America/Mexico_City", "America/Tijuana")
    }
    # Los números de recibo son de cada organización, y nadie ve los de quien está bloqueado.
    for salida in zonas.values():
        assert [r["numero"] for r in salida["recibos"]] == list(range(1, len(salida["recibos"]) + 1))
        assert [c is None for c in salida["cuentas"]] == [c["paciente"] == 2 for c in ENTRADA["citas"]]
    muestra = {"entrada": ENTRADA, "zonas": zonas}
    if os.environ.get("MONALI_MUESTRA_LITE"):
        MUESTRA.write_text(json.dumps(muestra, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    assert muestra == json.loads(MUESTRA.read_text(encoding="utf-8"))
