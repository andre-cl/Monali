"""La tabla de CACHES (settings/base.py).

En una migración y no en el entrypoint: restaurar un respaldo anterior borra el esquema y
solo corre `migrate`; sin la tabla, cada petición pública daría 500.
"""

from django.core.management import call_command
from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps


def crear_tabla(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    call_command("createcachetable", database=schema_editor.connection.alias)  # no falla si ya existe


class Migration(migrations.Migration):
    dependencies = [("scheduling", "0009_precio_al_completar")]

    operations = [migrations.RunPython(crear_tabla, migrations.RunPython.noop)]
