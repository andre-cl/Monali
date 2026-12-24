import csv
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import transaction
from django.utils.translation import gettext as _

from apps.country_mx.cie import leer_tabulacion_oms
from apps.country_mx.models import CieCode


class Command(BaseCommand):
    help = (
        "Importa un catálogo CIE (reemplaza esa versión): un CSV con columnas clave,descripcion"
        " (y uri en CIE-11) o, con --formato oms, el zip de la tabulación simple de la OMS."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("archivo", type=Path)
        # "--edicion" porque Django ya usa --version en todos los comandos.
        parser.add_argument("--edicion", choices=CieCode.Version.values, required=True)
        parser.add_argument("--formato", choices=["csv", "oms"], default="csv")

    def handle(self, *args: Any, **options: Any) -> None:
        version = options["edicion"]
        if options["formato"] == "oms":
            try:
                codes = leer_tabulacion_oms(options["archivo"])
            except ValueError as exc:
                raise CommandError(
                    _("%(archivo)s no es la tabulación simple de la OMS (SimpleTabulation…zip).")
                    % {"archivo": options["archivo"]}
                ) from exc
        else:
            codes = self._read_csv(options["archivo"], uri_required=version == CieCode.Version.CIE11)
        with transaction.atomic():
            CieCode.objects.filter(version=version).delete()
            CieCode.objects.bulk_create(
                CieCode(version=version, code=code, description=description, uri=uri)
                for code, (description, uri) in codes.items()
            )
        self.stdout.write(_("Se importaron %(n)s claves (%(v)s).") % {"n": len(codes), "v": version})

    def _read_csv(self, path: Path, uri_required: bool) -> dict[str, tuple[str, str]]:
        try:
            with path.open(newline="", encoding="utf-8-sig") as file:
                rows = list(csv.DictReader(file))
        except OSError as exc:
            raise CommandError(_("No se pudo leer %(archivo)s.") % {"archivo": path}) from exc
        columns = {"clave", "descripcion"} | ({"uri"} if uri_required else set())
        if not rows or not columns <= set(rows[0]):
            # La licencia de la CIE-11 exige guardar la URI junto a la clave.
            raise CommandError(_("El CSV debe tener las columnas %(c)s.") % {"c": ", ".join(sorted(columns))})
        codes: dict[str, tuple[str, str]] = {}
        errors = []
        for line, row in enumerate(rows, start=2):  # la línea 1 es el encabezado
            code, description, uri = (
                (row.get("clave") or "").strip().upper(),
                (row.get("descripcion") or "").strip(),
                (row.get("uri") or "").strip(),
            )
            if (
                not code
                or not description
                or (uri_required and not uri)
                or len(code) > 20
                or len(description) > 500
                or len(uri) > 200
            ):
                errors.append(_("línea %(n)s: falta un dato o es demasiado largo") % {"n": line})
            elif code in codes:
                errors.append(_("línea %(n)s: clave repetida %(clave)s") % {"n": line, "clave": code})
            else:
                codes[code] = (description, uri)
        if errors:
            raise CommandError(_("No se importó nada:") + "\n  " + "\n  ".join(errors[:20]))
        return codes
