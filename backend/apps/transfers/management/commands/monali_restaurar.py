import tempfile
from getpass import getpass
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.utils.translation import gettext as _

from apps.crypto.envelope import CryptoError
from apps.transfers import destinations, services


class Command(BaseCommand):
    help = (
        "Restaura un respaldo en una instalación nueva (sin organización) y luego corre migrate "
        "y verifica la bitácora. Necesita la misma llave maestra (MONALI_MASTER_KEY_FILE)."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "respaldo", nargs="?", help="Ruta a un archivo .monali-respaldo o nombre en el destino."
        )
        parser.add_argument("--listar", action="store_true", help="Lista los respaldos del destino.")
        parser.add_argument("--frase-archivo", help="Archivo con la frase (si no, se pregunta).")

    def handle(self, *args: Any, **options: Any) -> None:
        if options["listar"]:
            dest = destinations.destination()
            for entry in sorted(dest.list() if dest else []):
                self.stdout.write(f"{entry.nombre}\t{entry.tamano}\t{entry.fecha:%Y-%m-%d %H:%M}")
            return
        if not options["respaldo"]:
            raise CommandError(_("Indica el respaldo a restaurar (ruta o nombre) o usa --listar."))
        if services.installed():
            raise CommandError(
                _("Esta instalación ya tiene datos; solo se restaura en una instalación nueva.")
            )
        file = options["frase_archivo"]
        frase = Path(file).read_text().strip() if file else getpass(_("Frase de respaldo: "))
        with tempfile.TemporaryDirectory(prefix="monali-descarga-") as tmp:
            path = Path(options["respaldo"])
            try:
                if not path.is_file():
                    path = Path(tmp) / "respaldo"
                    services.fetch(options["respaldo"], path)
                services.restore(path, frase)
            except CryptoError as exc:
                raise CommandError(services.crypto_message(exc)) from exc
            except (services.RestoreError, services.NotConfiguredError, ValueError, OSError) as exc:
                raise CommandError(str(exc)) from exc
        self.stdout.write(self.style.SUCCESS(_("Respaldo restaurado.")))
