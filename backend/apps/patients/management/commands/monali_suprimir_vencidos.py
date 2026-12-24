from typing import Any

from django.core.management.base import BaseCommand, CommandParser
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.audit.services import record
from apps.patients.models import Patient
from apps.patients.services import retention_ends


class Command(BaseCommand):
    help = (
        "Borra de verdad a los pacientes bloqueados por una solicitud ARCO cuyo plazo de "
        "conservación ya venció. Los archivados nunca se borran."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--simular", action="store_true", help="Solo cuenta, no borra.")

    def handle(self, *args: Any, **options: Any) -> None:
        now = timezone.now()
        blocked = Patient.unscoped.filter(blocked_at__isnull=False).select_related("organization")
        expired = [p for p in blocked if retention_ends(p, p.organization) <= now]
        if not options["simular"]:
            for patient in expired:
                with transaction.atomic():
                    record("pacientes.suprimido", organization_id=patient.organization_id, obj=patient)
                    patient.delete()
        verb = _("Se suprimirían") if options["simular"] else _("Se suprimieron")
        self.stdout.write(_("%(verbo)s %(n)s pacientes.") % {"verbo": verb, "n": len(expired)})
