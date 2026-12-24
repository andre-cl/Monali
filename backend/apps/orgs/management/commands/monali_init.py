import getpass
import os
from typing import Any

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.utils.translation import gettext as _

from apps.crypto.keys import build_user_bundle
from apps.orgs.models import Organization
from apps.orgs.services import create_first_org, setup_token


class Command(BaseCommand):
    help = "Primer arranque: crea la organización y su administrador, o imprime el token del asistente web."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--organizacion", help="Nombre de la organización o consultorio.")
        parser.add_argument("--email", help="Correo del administrador.")
        parser.add_argument("--nombre", default="", help="Nombre completo del administrador.")
        parser.add_argument("--cedula", default="", help="Cédula profesional del administrador (queda fija).")
        parser.add_argument(
            "--token",
            action="store_true",
            help="Solo imprime el token del asistente web si falta configurar.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        exists = Organization.objects.exists()
        if options["token"]:
            if not exists:
                self.stdout.write(
                    _("Monali aún no está configurado. Abre /bienvenida y usa este token: %(token)s")
                    % {"token": setup_token()}
                )
            return
        if exists:
            raise CommandError(_("Ya existe una organización; el primer arranque solo se hace una vez."))
        if not options["organizacion"] or not options["email"]:
            raise CommandError(_("Indica --organizacion y --email."))
        password = os.environ.get("MONALI_INIT_PASSWORD") or self._ask_password()
        try:
            validate_password(password, get_user_model()(email=options["email"], full_name=options["nombre"]))
        except ValidationError as exc:
            raise CommandError(" ".join(exc.messages)) from exc
        # Esta consola corre en el servidor, así que aquí hacemos lo que en la web hace el navegador:
        # derivar las llaves de la contraseña. La contraseña no se guarda ni se manda a ningún lado.
        bundle, client_secrets = build_user_bundle(password, settings.KDF_OPSLIMIT, settings.KDF_MEMLIMIT)
        create_first_org(
            options["organizacion"],
            options["email"],
            bundle,
            options["nombre"].strip(),
            options["cedula"].strip(),
        )
        self.stdout.write(self.style.SUCCESS(_("Listo. Ya puedes iniciar sesión con %(email)s.") % options))
        self.stdout.write(
            _(
                "Llave de recuperación (guárdala impresa y fuera de la computadora; no se vuelve a mostrar):"
                "\n\n    %(llave)s\n"
            )
            % {"llave": client_secrets["recuperacion"]}
        )

    def _ask_password(self) -> str:
        password = getpass.getpass(_("Contraseña: "))
        if password != getpass.getpass(_("Repite la contraseña: ")):
            raise CommandError(_("Las contraseñas no coinciden."))
        return password
