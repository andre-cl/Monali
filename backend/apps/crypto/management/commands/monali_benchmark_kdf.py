import time
from typing import Any

from django.core.management.base import BaseCommand, CommandParser
from django.utils.translation import gettext as _

from apps.crypto.keys import derive_master

MIB = 1024**2
MIN_OPS, MIN_MEM = 2, 64 * MIB  # "interactive" de libsodium: el piso que acepta el servidor


class Command(BaseCommand):
    help = "Mide Argon2id en esta máquina y sugiere MONALI_KDF_OPSLIMIT y MONALI_KDF_MEMLIMIT."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--objetivo", type=float, default=0.5, help="Segundos buscados (0.5).")
        parser.add_argument("--max-memoria", type=int, default=512, help="Tope de memoria en MiB (512).")

    def _seconds(self, ops: int, mem: int) -> float:
        start = time.perf_counter()
        derive_master("prueba-de-velocidad", bytes(16), ops, mem)
        return time.perf_counter() - start

    def handle(self, *args: Any, **options: Any) -> None:
        target, max_mem = options["objetivo"], options["max_memoria"] * MIB
        ops, mem = MIN_OPS, MIN_MEM
        seconds = self._seconds(ops, mem)
        # Primero más memoria (lo que más encarece los ataques con GPU), luego más pasadas.
        while seconds < target / 2 and mem * 2 <= max_mem:
            mem *= 2
            seconds = self._seconds(ops, mem)
        while seconds < target * 0.75:
            ops += 1
            seconds = self._seconds(ops, mem)
        self.stdout.write(
            _("Argon2id con %(ops)s pasadas y %(mib)s MiB tardó %(s).2f s en esta máquina.")
            % {"ops": ops, "mib": mem // MIB, "s": seconds}
        )
        self.stdout.write(f"\nMONALI_KDF_OPSLIMIT={ops}\nMONALI_KDF_MEMLIMIT={mem}\n")
        self.stdout.write(
            _(
                "Ojo: con estos valores el cálculo corre en el navegador de cada usuario, que con "
                "WebAssembly suele ser 2 a 3 veces más lento, y un celular tiene menos memoria. "
                "Pruébalo desde el dispositivo más lento que vaya a usar Monali."
            )
        )
