from django.apps import AppConfig
from django.db.models.signals import post_migrate


class CountryMxConfig(AppConfig):
    name = "apps.country_mx"
    label = "country_mx"

    def ready(self) -> None:
        from apps.country_mx.cie import sincronizar_cie11

        post_migrate.connect(sincronizar_cie11, sender=self)
