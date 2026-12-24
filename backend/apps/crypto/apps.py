from django.apps import AppConfig
from django.db.models.signals import post_migrate


class CryptoConfig(AppConfig):
    name = "apps.crypto"
    label = "crypto"

    def ready(self) -> None:
        from apps.crypto import checks  # noqa: F401  # registra el check de la llave maestra
        from apps.crypto.services import revoke_unentitled_keys

        post_migrate.connect(revoke_unentitled_keys, sender=self)
