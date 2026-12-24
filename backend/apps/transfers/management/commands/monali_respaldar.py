from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.utils.translation import gettext as _

from apps.transfers import services


class Command(BaseCommand):
    help = "Respalda la base de datos y los adjuntos, cifrados, en MONALI_RESPALDO_DESTINO."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--si-toca",
            action="store_true",
            help="Solo si hay destino y frase y el último respaldo tiene más de 23 h (lo usa el contenedor).",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        if options["si_toca"] and not services.due():
            return
        try:
            name = services.create_backup()
        except services.NotConfiguredError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(self.style.SUCCESS(_("Respaldo creado: %(nombre)s") % {"nombre": name}))
