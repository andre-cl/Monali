from django.db import migrations
from django.db.backends.base.schema import BaseDatabaseSchemaEditor
from django.db.migrations.state import StateApps

from apps.audit.triggers import create_sql, drop_sql

TABLE, PREFIX = "templates_engine_templateversion", "plantilla_version"


def create(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    for statement in create_sql(schema_editor.connection.vendor, TABLE, PREFIX):
        schema_editor.execute(statement)


def drop(apps: StateApps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    for statement in drop_sql(schema_editor.connection.vendor, TABLE, PREFIX):
        schema_editor.execute(statement)


class Migration(migrations.Migration):
    dependencies = [("templates_engine", "0001_initial")]
    operations = [migrations.RunPython(create, drop)]
