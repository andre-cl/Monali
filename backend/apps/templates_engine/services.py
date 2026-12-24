import hashlib
from typing import Any

from django.conf import settings
from django.db import connection, transaction
from django.db.migrations.loader import MigrationLoader
from django.db.migrations.recorder import MigrationRecorder
from django.db.models import Max
from django.utils.translation import gettext as _

from apps.core_country import installed_countries
from apps.templates_engine.models import Template, TemplateVersion
from apps.templates_engine.validation import (
    ASSESSMENT,
    CONSENT,
    NOTE,
    Problem,
    TemplateError,
    parse_template,
)

BUILTIN_DIR = settings.REPO_DIR / "content" / "templates"
ASSESSMENTS_DIR = settings.REPO_DIR / "content" / "assessments"
APPS_DIR = settings.BASE_DIR / "apps"  # consentimientos base: los da cada país (regla 9)


def add_version(
    template: Template, source: str, definition: dict[str, Any], author_id: int | None
) -> TemplateVersion:
    """Versión siguiente. Llamar dentro de una transacción con la plantilla bloqueada."""
    last = template.versions.aggregate(n=Max("version"))["n"] or 0
    return TemplateVersion.objects.create(
        template=template,
        version=last + 1,
        source=source,
        definition=definition,
        sha256=hashlib.sha256(source.encode()).hexdigest(),
        author_id=author_id,
    )


def sync_builtin_templates(**_kwargs: Any) -> None:
    """Carga content/templates/*.yaml (notas), content/assessments/*.yaml (pruebas) y
    apps/country_xx/content/consentimientos/*.yaml de cada país instalado. Si un
    archivo cambió desde la última versión, crea otra. Corre tras cada `migrate` (post_migrate).
    Un archivo inválido es un error de Monali: falla. Una prueba sin licencia válida no carga."""
    leaves = MigrationLoader(connection).graph.leaf_nodes("templates_engine")
    if not set(leaves) <= set(MigrationRecorder(connection).applied_migrations()):
        return  # migrate hacia atrás: las tablas aún no tienen la forma de los modelos
    files = [(p, Template.Kind.NOTA, NOTE) for p in sorted(BUILTIN_DIR.glob("*.yaml"))]
    files += [(p, Template.Kind.PRUEBA, ASSESSMENT) for p in sorted(ASSESSMENTS_DIR.glob("*.yaml"))]
    for code in installed_countries():
        consents = APPS_DIR / f"country_{code}" / "content" / "consentimientos"
        files += [(p, Template.Kind.CONSENTIMIENTO, CONSENT) for p in sorted(consents.glob("*.yaml"))]
    for path, kind, schema in files:
        source = path.read_text()
        definition = parse_template(source, schema)
        if kind == Template.Kind.PRUEBA and "licencia" not in definition:
            # El esquema no la exige (una prueba propia no la lleva); una incluida sí (fase 8).
            raise TemplateError([Problem(1, _("falta '%(campo)s'") % {"campo": "licencia"})])
        with transaction.atomic():
            # update_or_create bloquea la fila y corrige el tipo si una migración hacia atrás y
            # adelante lo dejó en su valor por omisión ("nota").
            template, _created = Template.objects.update_or_create(
                organization=None, key=definition["clave"], defaults={"kind": kind}
            )
            latest = template.versions.order_by("-version").first()
            if latest is None or latest.sha256 != hashlib.sha256(source.encode()).hexdigest():
                add_version(template, source, definition, None)
