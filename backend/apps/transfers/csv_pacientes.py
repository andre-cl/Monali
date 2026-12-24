"""Pacientes desde un CSV (fase 12d). Capa A: el servidor la cifra como en un alta normal.

Una sola llamada: con `confirmar=false` es la vista previa (mapeo adivinado, errores y duplicados
por fila); con `confirmar=true` crea todo o nada. Los duplicados se omiten para poder reimportar
la misma lista.
"""

import csv
import io
import re
from datetime import date, datetime
from typing import Any

from django.db import transaction
from django.http import HttpRequest
from django.utils.translation import gettext as _
from ninja import Router, Schema

from apps.audit.services import record
from apps.core_country import get_country_pack
from apps.orgs.permissions import DeniedError, requires
from apps.patients.api import clean_patient
from apps.patients.models import Patient
from apps.patients.services import fold, get_data, set_data

router = Router(tags=["importaciones"])

MAX_BYTES = 2 * 1024 * 1024
MAX_FILAS = 5000
PREVIA = 20
CAMPOS = ("nombres", "apellidos", "fecha_nacimiento", "sexo", "telefono", "email", "domicilio", "liga")
# Encabezados comunes que no son el nombre del campo tal cual (ya sin acentos ni espacios).
ALIAS = {"fechadenacimiento": "fecha_nacimiento", "nacimiento": "fecha_nacimiento", "correo": "email",
         "correoelectronico": "email", "nombre": "nombres", "apellido": "apellidos"}  # fmt: skip


class CsvIn(Schema):
    texto: str
    mapeo: dict[str, str] | None = None  # columna del CSV → campo; None = adivinar
    confirmar: bool = False


def _campos() -> list[str]:
    return [*CAMPOS, *(f"pais.{c}" for c in get_country_pack().patient_fields)]


def _llano(texto: str) -> str:
    return re.sub(r"[^a-z0-9]", "", fold(texto))


def _adivinar(columnas: list[str]) -> dict[str, str]:
    por_nombre = {_llano(c.split(".")[-1]): c for c in _campos()}
    out: dict[str, str] = {}
    for col in columnas:
        llano = _llano(col)
        campo = por_nombre.get(llano) or ALIAS.get(llano)
        if campo and campo not in out.values():
            out[col] = campo
    return out


def _fecha(valor: str) -> date | None:
    if not valor:
        return None
    for formato in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(valor, formato).date()
        except ValueError:
            pass
    raise DeniedError(400, "datos", _("Fecha ilegible: usa DD/MM/AAAA o AAAA-MM-DD."))


def _fila(crudo: dict[str, str], mapeo: dict[str, str]) -> dict[str, Any]:
    data: dict[str, Any] = {"pais": {}}
    for col, campo in mapeo.items():
        valor = (crudo.get(col) or "").strip()
        if campo.startswith("pais."):
            data["pais"][campo[5:]] = valor
        else:
            data[campo] = valor
    data["fecha_nacimiento"] = _fecha(data.get("fecha_nacimiento", ""))
    return clean_patient(data)


def _llaves(data: dict[str, Any]) -> list[tuple[str, ...]]:
    """Cómo se reconoce a alguien que ya está: su CURP (u otro campo del país) o nombre y fecha."""
    out = [("pais", k, v) for k, v in data.get("pais", {}).items()]
    nacimiento = data.get("fecha_nacimiento") or ""
    nombre = (fold(data.get("nombres", "")), fold(data.get("apellidos", "")), nacimiento)
    return [*out, nombre]


def _leer(texto: str) -> tuple[list[str], list[dict[str, str]]]:
    if len(texto.encode()) > MAX_BYTES:
        raise DeniedError(400, "tamano", _("El CSV pasa de 2 MB."))
    try:
        dialecto: Any = csv.Sniffer().sniff(texto[:4096], delimiters=",;\t")
    except csv.Error:
        dialecto = csv.excel
    lector = csv.DictReader(io.StringIO(texto.lstrip("﻿")), dialect=dialecto)
    filas = list(lector)
    if len(filas) > MAX_FILAS:
        raise DeniedError(400, "tamano", _("El CSV pasa de %(n)s filas.") % {"n": MAX_FILAS})
    return list(lector.fieldnames or []), filas


@router.post("")
@requires("importar")
def import_csv(request: HttpRequest, body: CsvIn) -> dict[str, Any]:
    columnas, crudas = _leer(body.texto)
    mapeo = body.mapeo if body.mapeo is not None else _adivinar(columnas)
    mapeo = {c: f for c, f in mapeo.items() if f}  # columna sin campo = se ignora
    campos = set(mapeo.values())
    if set(mapeo) - set(columnas) or campos - set(_campos()) or not {"nombres", "apellidos"} <= campos:
        msg = _("Asigna columnas a nombres y apellidos, y solo a campos conocidos.")
        raise DeniedError(400, "mapeo", msg)

    vistos = {k for p in Patient.objects.all() for k in _llaves(get_data(p))}
    errores: list[dict[str, Any]] = []
    duplicados: list[int] = []
    nuevos: list[dict[str, Any]] = []
    previa: list[dict[str, Any]] = []
    for n, crudo in enumerate(crudas, start=2):  # la fila 1 es el encabezado
        try:
            data = _fila(crudo, mapeo)
        except DeniedError as exc:
            errores.append({"fila": n, "mensaje": exc.message})
            data = {c: (crudo.get(col) or "") for col, c in mapeo.items()}
        else:
            llaves = _llaves(data)
            if vistos.intersection(llaves):
                duplicados.append(n)
            else:
                vistos.update(llaves)
                nuevos.append(data)
        if len(previa) < PREVIA:
            previa.append(data)

    if not body.confirmar:
        return {"columnas": columnas, "campos": _campos(), "mapeo": mapeo, "filas": previa,
                "errores": errores, "duplicados": duplicados, "total": len(crudas)}  # fmt: skip
    if errores:
        msg = _("Corrige las filas con error antes de importar.")
        raise DeniedError(422, "filas", msg, {"errores": errores})
    org = request.membership.organization  # type: ignore[attr-defined]
    with transaction.atomic():
        for data in nuevos:
            patient = Patient(organization=org)
            set_data(patient, data)
            patient.save()
            record("pacientes.alta", request=request, obj=patient, data={"origen": "csv"})
        resumen = {"filas": len(crudas), "creados": len(nuevos), "omitidos": len(duplicados)}
        record("importacion.csv", request=request, data=resumen)
    return {"creados": len(nuevos), "omitidos": len(duplicados)}
