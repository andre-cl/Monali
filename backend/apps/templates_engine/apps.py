from django.apps import AppConfig
from django.db.models.signals import post_migrate


class TemplatesEngineConfig(AppConfig):
    name = "apps.templates_engine"
    label = "templates_engine"

    def ready(self) -> None:
        from apps.templates_engine.services import sync_builtin_templates

        post_migrate.connect(sync_builtin_templates, sender=self)
