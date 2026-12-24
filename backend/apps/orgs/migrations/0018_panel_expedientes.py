"""El subpanel «expedientes» de Inicio se partió en «notas_sin_firmar» y «tareas_vencidas».

Quien lo tenía en su acomodo guardado conserva el lugar, ahora con las notas sin firmar; sin esto,
/api/panel lo filtraría por no estar en el catálogo y desaparecería sin aviso."""

from typing import Any

from django.db import migrations


def renombrar(panel: list[dict[str, Any]], viejo: str, nuevo: str) -> list[dict[str, Any]]:
    return [c | {"id": nuevo} if c["id"] == viejo else c for c in panel]


def _migrar(viejo: str, nuevo: str) -> Any:
    def run(apps: Any, schema_editor: Any) -> None:
        Membership = apps.get_model("orgs", "Membership")
        for m in Membership.objects.exclude(panel=None).only("panel"):
            if any(c["id"] == viejo for c in m.panel):
                Membership.objects.filter(pk=m.pk).update(panel=renombrar(m.panel, viejo, nuevo))

    return run


class Migration(migrations.Migration):
    dependencies = [("orgs", "0017_panel_acomodo")]

    operations = [
        migrations.RunPython(
            _migrar("expedientes", "notas_sin_firmar"), _migrar("notas_sin_firmar", "expedientes")
        ),
    ]
