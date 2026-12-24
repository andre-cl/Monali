from django.apps import AppConfig


class OrgsConfig(AppConfig):
    name = "apps.orgs"
    label = "orgs"

    def ready(self) -> None:
        from apps.orgs import checks  # noqa: F401  # registra el system check de permisos
