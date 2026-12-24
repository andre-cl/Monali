"""CURP sintéticas válidas para pruebas y monali_seed (Faker es_MX no respeta todas las reglas)."""

import random
from datetime import date

from apps.country_mx.curp import ENTIDADES, check_digit

_CONSONANTES = "BCDFGHJKLMNPQRSTVWXYZ"
_VOCALES = "AEIOU"


def synthetic_curp(rng: random.Random, born: date | None = None) -> str:
    born = born or date(rng.randint(1940, 2015), rng.randint(1, 12), rng.randint(1, 28))
    letters = rng.choice(_CONSONANTES) + rng.choice(_VOCALES) + rng.choice(_CONSONANTES) * 2
    homoclave = str(rng.randint(0, 9)) if born.year < 2000 else rng.choice("ABCDEFGHIJ")
    first17 = (
        f"{letters}{born:%y%m%d}{rng.choice('HM')}{rng.choice(sorted(ENTIDADES))}"
        f"{''.join(rng.choice(_CONSONANTES) for _ in range(3))}{homoclave}"
    )
    return first17 + str(check_digit(first17))
