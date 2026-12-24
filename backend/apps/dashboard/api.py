"""/api/panel: el acomodo de Inicio de cada quien (fase 11e).

Solo guarda ids del catálogo y su caja en la cuadrícula, nunca datos: cada subpanel pide sus números
a su propio endpoint, que vuelve a revisar el permiso. (/api/tablero es lo que necesita atención.)
"""

from typing import Any, Literal

from django.http import HttpRequest
from django.utils.translation import gettext as _
from ninja import Field, Router, Schema

from apps.assessments.api import _result_out
from apps.assessments.models import Result
from apps.audit.services import record as audit
from apps.crypto.keys import b64e
from apps.crypto.models import RecordKeyGrant
from apps.orgs.models import Membership, Organization, Role
from apps.orgs.permissions import DeniedError, can, requires
from apps.records.api import grant_out, my_records
from apps.records.models import RecordEntry, Section

router = Router(tags=["panel"])

COLUMNAS = 12
FILAS = 12  # Inicio mide una pantalla de escritorio, sin scroll: las filas se estiran al alto
_NUMERO, _GRAFICA, _BLOQUE, _COLUMNA = (3, 2), (COLUMNAS, 4), (8, 4), (4, 4)

# Declarado en código, como la matriz: id → (acción que lo deja ver, ancho y alto por omisión).
CATALOGO: dict[str, tuple[str, int, int]] = {
    # Los bloques de Mi día: piden /api/mi-dia, que exige agenda.ver.
    "citas_hoy": ("agenda.ver", *_BLOQUE),
    "ya_pasaron": ("agenda.ver", *_BLOQUE),
    "semana": ("agenda.ver", *_COLUMNA),
    "notas_sin_firmar": ("expedientes.ver", *_COLUMNA),
    "tareas_vencidas": ("expedientes.ver", *_COLUMNA),
    # Lo anotado «Para la siguiente sesión» del paciente de mi siguiente cita (/api/mi-dia/siguiente).
    "siguiente_sesion": ("expedientes.ver", *_COLUMNA),
    "cobrado": ("finanzas.ver", *_NUMERO),
    "pendiente": ("finanzas.ver", *_NUMERO),
    "gastos": ("finanzas.ver", *_NUMERO),
    "utilidad": ("finanzas.ver", *_NUMERO),
    "citas_completadas": ("finanzas.ver", *_NUMERO),
    "no_asistio": ("finanzas.ver", *_NUMERO),
    "pacientes_nuevos": ("finanzas.ver", *_NUMERO),
    "pacientes_activos": ("finanzas.ver", *_NUMERO),
    "pacientes_total": ("finanzas.ver", *_NUMERO),  # Estadísticas
    # Gráficas (fase 11f).
    "serie_mensual": ("finanzas.ver", *_GRAFICA),
    "ocupacion": ("finanzas.ver", *_GRAFICA),
    "por_terapeuta": ("finanzas.comparar", *_GRAFICA),
    # Clínicos (fase 11g): se calculan en el navegador; alertas sale de /api/tablero.
    "alertas_activas": ("expedientes.ver", *_NUMERO),
    "diagnosticos_frecuentes": ("expedientes.ver", *_GRAFICA),
    "evolucion_pruebas": ("pruebas.ver", *_GRAFICA),
}
SOLO_MULTI = {"por_terapeuta"}  # con un solo usuario no hay a quién comparar
PAGE = 200  # expedientes por página de /api/panel/clinico


def _caja(id_: str, x: int, y: int, w: int, h: int) -> dict[str, Any]:
    return {"id": id_, "x": x, "y": y, "w": w, "h": h}


def _fluir(ids: list[str], y: int = 0) -> list[dict[str, Any]]:
    """Coloca de izquierda a derecha en filas desde la fila y; cada fila tan alta como su caja más alta."""
    cajas, x, alto = [], 0, 0
    for id_ in ids:
        _, w, h = CATALOGO[id_]
        if x + w > COLUMNAS:
            x, y, alto = 0, y + alto, 0
        cajas.append(_caja(id_, x, y, w, h))
        x, alto = x + w, max(alto, h)
    return cajas


# Las citas a la izquierda; a la derecha, la siguiente sesión y lo pendiente de mis expedientes.
# «Esta semana» queda en el menú del editor.
_MI_DIA = [
    _caja("citas_hoy", 0, 0, 8, 4),
    _caja("siguiente_sesion", 8, 0, 4, 4),
    _caja("ya_pasaron", 0, 4, 8, 4),
    _caja("notas_sin_firmar", 8, 4, 4, 2),
    _caja("tareas_vencidas", 8, 6, 4, 2),
]
_DINERO = ["cobrado", "pendiente", "gastos", "utilidad"]


def _franja(numeros: list[str]) -> list[dict[str, Any]]:
    """Bajo Mi día: cuatro números de dos en dos a la izquierda y la serie mensual a la derecha."""
    cajas = [_caja(n, 3 * (i % 2), 8 + 2 * (i // 2), 3, 2) for i, n in enumerate(numeros)]
    return [*cajas, _caja("serie_mensual", 6, 8, 6, 4)]


# Lo demás del catálogo no cabe en una pantalla: queda en el menú del editor.
PRESETS: dict[str, list[dict[str, Any]]] = {
    Role.ADMIN: _MI_DIA + _franja(_DINERO),
    Role.TERAPEUTA: _MI_DIA + _franja(["cobrado", "pendiente", "no_asistio", "alertas_activas"]),
    # Sin expedientes: la semana sube junto a las citas.
    Role.RECEPCIONISTA: [
        _caja("citas_hoy", 0, 0, 8, 4),
        _caja("semana", 8, 0, 4, 4),
        _caja("ya_pasaron", 0, 4, 8, 4),
    ],
    Role.AUDITOR: _fluir([*_DINERO, "serie_mensual"]),
}


class Colocado(Schema):
    id: str
    x: int = Field(ge=0, lt=COLUMNAS)
    y: int = Field(ge=0, lt=FILAS)
    w: int = Field(ge=2, le=COLUMNAS)
    h: int = Field(ge=2, le=12)
    # El periodo del widget, relativo a hoy: «semana, 1» es la semana pasada.
    periodo: Literal["mes", "semana"] = "mes"
    atras: int = Field(0, ge=0, le=12)
    # De qué cita sale «Para la siguiente sesión»: la próxima de hoy o la próxima de cualquier día.
    alcance: Literal["hoy", "proxima"] = "hoy"


class PanelIn(Schema):
    widgets: list[Colocado]


def _ofrecidos(member: Membership) -> list[str]:
    multi = member.organization.mode == Organization.Mode.MULTI
    return [
        w for w, (a, _w, _h) in CATALOGO.items() if can(member.role, a) and (multi or w not in SOLO_MULTI)
    ]


def _out(member: Membership) -> dict[str, list[dict[str, Any]]]:
    ofrecidos = _ofrecidos(member)
    guardados = PRESETS.get(member.role, []) if member.panel is None else member.panel
    return {
        "ofrecidos": [{"id": w, "w": CATALOGO[w][1], "h": CATALOGO[w][2]} for w in ofrecidos],
        # Se filtra al leer: si el rol cambia o pierde un permiso, su subpanel desaparece.
        # Y lo que quedó bajo la pantalla (acomodos de antes del tope de filas) también.
        "widgets": [c for c in guardados if c["id"] in ofrecidos and c["y"] + c["h"] <= FILAS],
    }


def _encimados(cajas: list[Colocado]) -> bool:
    celdas = [(c.x + i, c.y + j) for c in cajas for i in range(c.w) for j in range(c.h)]
    return len(celdas) != len(set(celdas))


@router.get("")
@requires("panel.usar")
def get_panel(request: HttpRequest) -> dict[str, list[dict[str, Any]]]:
    return _out(request.membership)  # type: ignore[attr-defined]


@router.put("")
@requires("panel.usar")
def set_panel(request: HttpRequest, body: PanelIn) -> dict[str, list[dict[str, Any]]]:
    member: Membership = request.membership  # type: ignore[attr-defined]
    ids = [c.id for c in body.widgets]
    if len(set(ids)) != len(ids) or not set(ids) <= set(_ofrecidos(member)):
        raise DeniedError(400, "widget", _("Ese widget no está disponible para tu rol."))
    fuera = any(c.x + c.w > COLUMNAS or c.y + c.h > FILAS for c in body.widgets)
    if fuera or _encimados(body.widgets):
        raise DeniedError(400, "acomodo", _("Los subpaneles no caben así en la cuadrícula."))
    if any(c.id == "serie_mensual" and c.periodo == "semana" for c in body.widgets):
        raise DeniedError(400, "periodo", _("La serie mensual solo se filtra por mes."))
    # Sin los valores por omisión: una caja de «este mes» se guarda sin periodo.
    member.panel = [c.dict(exclude_defaults=True) for c in body.widgets]
    Membership.objects.filter(pk=member.pk).update(panel=member.panel)
    return _out(member)


@router.delete("")
@requires("panel.usar")
def reset_panel(request: HttpRequest) -> dict[str, list[dict[str, Any]]]:
    member: Membership = request.membership  # type: ignore[attr-defined]
    member.panel = None
    Membership.objects.filter(pk=member.pk).update(panel=None)
    return _out(member)


@router.get("/clinico")
@requires("expedientes.ver")
def clinical(request: HttpRequest, despues: int = 0) -> dict[str, Any]:
    """Una página de sobres de diagnósticos y pruebas de mis expedientes (fase 11g).
    El navegador los descifra y calcula; la capa B nunca se agrega en el servidor."""
    visibles = my_records(request)
    # Por cursor de id, como /api/exportaciones/{uid}/expedientes: estable aunque se creen expedientes.
    page = list(visibles.filter(id__gt=despues).order_by("id")[: PAGE + 1])
    more = len(page) > PAGE
    records = page[:PAGE]
    uids = [r.uid for r in records]
    grants: dict[Any, list[dict[str, Any]]] = {}
    mine = RecordKeyGrant.objects.filter(user_id=request.user.pk, record_key__record_uid__in=uids)
    for g in mine.select_related("record_key").order_by("record_key__version"):
        grants.setdefault(g.record_key.record_uid, []).append(grant_out(g))
    dx: dict[int, RecordEntry] = {}
    for e in RecordEntry.objects.filter(record__in=records, section=Section.DIAGNOSTICOS).order_by("version"):
        dx[e.record_id] = e  # la última versión gana
    results: dict[int, list[dict[str, Any]]] = {}
    if can(request.membership.role, "pruebas.ver"):  # type: ignore[attr-defined]
        found = Result.objects.filter(record__in=records).select_related("template_version__template")
        for r in found.order_by("applied_at", "id"):
            results.setdefault(r.record_id, []).append(_result_out(r))
    out = [
        {
            "uid": r.uid,
            "llaves": grants.get(r.uid, []),
            "diagnosticos": (
                {"version": dx[r.id].version, "sobre": b64e(bytes(dx[r.id].env))} if r.id in dx else None
            ),
            "resultados": results.get(r.id, []),
        }
        for r in records
    ]
    # Un evento por página, no uno por expediente (como finanzas.serie).
    audit(
        "panel.clinico",
        request=request,
        data={
            "expedientes": len(out),
            "resultados": sum(len(v) for v in results.values()),
            "despues": despues,
        },
    )
    return {"expedientes": out, "siguiente": records[-1].pk if more else None}
