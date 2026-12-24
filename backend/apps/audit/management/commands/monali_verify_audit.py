from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.utils.translation import gettext as _

from apps.audit.services import broken_event


class Command(BaseCommand):
    help = "Verifica que la cadena de hashes de la bitácora no fue alterada."

    def handle(self, *args: Any, **options: Any) -> None:
        broken = broken_event()
        if broken is not None:
            raise CommandError(_("La bitácora fue alterada a partir del evento %(id)s.") % {"id": broken})
        self.stdout.write(self.style.SUCCESS(_("La bitácora está íntegra.")))
