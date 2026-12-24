"""Recordatorios de cita a 24 h: avisa de las citas confirmadas que empiezan en ese rango.

docker/entrypoint.sh lo corre cada 15 minutos; cada cita avisa una sola vez."""

from typing import Any

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.notifications.services import recordar_citas
from apps.orgs.models import Organization
from apps.orgs.scope import activate


class Command(BaseCommand):
    help = "Encola los recordatorios de cita de las próximas 24 horas."

    def handle(self, *args: Any, **options: Any) -> None:
        ahora = timezone.now()
        for org in Organization.objects.all():
            with activate(org.pk):
                recordar_citas(org, ahora)
