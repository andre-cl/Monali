"""El panel pasa de lista de ids a acomodo en cuadrícula. Nadie pierde lo que eligió.

Copia congelada de los tamaños de apps.dashboard.api: una migración no debe cambiar si el catálogo cambia.
"""

from typing import Any

from django.db import migrations

_GRAFICAS = {"serie_mensual", "ocupacion", "por_terapeuta", "diagnosticos_frecuentes", "evolucion_pruebas"}
_MI_DIA = [
    {"id": "citas_hoy", "x": 0, "y": 0, "w": 8, "h": 4},
    {"id": "expedientes", "x": 8, "y": 0, "w": 4, "h": 4},
    {"id": "ya_pasaron", "x": 0, "y": 4, "w": 8, "h": 4},
    {"id": "semana", "x": 8, "y": 4, "w": 4, "h": 4},
]


def acomodar(ids: list[str], rol: str) -> list[dict[str, Any]]:
    # El auditor no tenía Mi día; los demás lo conservan arriba, como lo veían.
    cajas = [] if rol == "auditor" else [dict(c) for c in _MI_DIA]
    x, y, alto = 0, 0 if rol == "auditor" else 8, 0
    for id_ in ids:
        w, h = (12, 4) if id_ in _GRAFICAS else (3, 2)
        if x + w > 12:
            x, y, alto = 0, y + alto, 0
        cajas.append({"id": id_, "x": x, "y": y, "w": w, "h": h})
        x, alto = x + w, max(alto, h)
    return cajas


def desacomodar(cajas: list[dict[str, Any]]) -> list[str]:
    return [c["id"] for c in sorted(cajas, key=lambda c: (c["y"], c["x"]))]


def adelante(apps: Any, schema_editor: Any) -> None:
    Membership = apps.get_model("orgs", "Membership")
    for m in Membership.objects.exclude(panel=None):
        if m.panel and isinstance(m.panel[0], str):
            m.panel = acomodar(m.panel, m.role)
            m.save(update_fields=["panel"])


def atras(apps: Any, schema_editor: Any) -> None:
    Membership = apps.get_model("orgs", "Membership")
    for m in Membership.objects.exclude(panel=None):
        if m.panel and isinstance(m.panel[0], dict):
            m.panel = desacomodar(m.panel)
            m.save(update_fields=["panel"])


class Migration(migrations.Migration):
    dependencies = [
        ("orgs", "0016_guardar_audio"),
    ]

    operations = [migrations.RunPython(adelante, atras)]
