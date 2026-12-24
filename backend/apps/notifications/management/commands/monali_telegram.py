"""Lee el bot de Telegram de cada organización y suscribe a los pacientes que abrieron su link.

docker/entrypoint.sh lo corre cada minuto (consulta periódica en vez de webhook: funciona
aunque Monali no sea accesible desde internet)."""

from typing import Any

from django.core.management.base import BaseCommand

from apps.notifications.channels import ChannelError
from apps.notifications.services import poll_telegram
from apps.orgs.models import Organization
from apps.orgs.scope import activate


class Command(BaseCommand):
    help = "Suscribe a los pacientes que abrieron su link de Telegram."

    def handle(self, *args: Any, **options: Any) -> None:
        for org in Organization.objects.all():
            with activate(org.pk):
                try:
                    poll_telegram(org)
                except ChannelError as exc:  # sin red o token revocado: se reintenta al minuto
                    self.stderr.write(f"monali_telegram: {org.pk}: {exc}")
