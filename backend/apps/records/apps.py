from django.apps import AppConfig


class RecordsConfig(AppConfig):
    name = "apps.records"
    label = "records"

    def ready(self) -> None:
        from apps.records import signals  # noqa: F401  # borra expedientes que se quedan sin pacientes
