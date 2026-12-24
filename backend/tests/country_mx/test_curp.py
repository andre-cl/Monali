import random
from datetime import date

import pytest

from apps.core_country import get_country_pack
from apps.country_mx.curp import validate_curp
from apps.country_mx.synthetic import synthetic_curp

pytestmark = pytest.mark.django_db  # get_country_pack lee el país de la organización

rng = random.Random(7731)


def test_synthetic_curps_are_valid() -> None:
    for _ in range(500):
        curp = synthetic_curp(rng)
        assert validate_curp(curp) == curp
    # Nacidos desde 2000 llevan letra en la homoclave.
    assert synthetic_curp(rng, date(2004, 5, 1))[16].isalpha()


def test_normalizes_case_and_spaces() -> None:
    curp = synthetic_curp(rng)
    assert validate_curp(f"  {curp.lower()} ") == curp


def _with_check_digit(first17: str) -> str:
    """Calcula el dígito verificador para armar casos de prueba."""
    alphabet = "0123456789ABCDEFGHIJKLMNÑOPQRSTUVWXYZ"
    total = sum(alphabet.index(c) * (18 - i) for i, c in enumerate(first17))
    return first17 + str((10 - total % 10) % 10)


@pytest.mark.parametrize(
    ("curp", "reason"),
    [
        ("", "vacía"),
        ("GODE561231HDFRRN0", "corta"),
        ("GODE561231HDFRRN091", "larga"),
        ("G0DE561231HDFRRN09", "dígito donde va letra"),
        (_with_check_digit("GODE561231HQORRN0"), "entidad QO (no existe)"),
        (_with_check_digit("GODE561231HDFLNO0"), "vocal en consonantes internas"),
        (_with_check_digit("GODE561331HDFRRN0"), "mes 13"),
        (_with_check_digit("GODE560230HDFRRN0"), "30 de febrero"),
        (_with_check_digit("GODE561231ZDFRRN0"), "sexo inválido"),
        (_with_check_digit("GODE561231HXXRRN0"), "entidad inexistente"),
        (_with_check_digit("GODE561231HDFAEN0"), "vocal donde va consonante"),
    ],
)
def test_rejects_invalid(curp: str, reason: str) -> None:
    with pytest.raises(ValueError):
        validate_curp(curp)


def test_rejects_wrong_check_digit() -> None:
    curp = synthetic_curp(rng)
    wrong = curp[:-1] + str((int(curp[-1]) + 1) % 10)
    with pytest.raises(ValueError, match="verificador"):
        validate_curp(wrong)


def test_century_comes_from_the_homoclave() -> None:
    # Posición 17: letra = nacido desde 2000; dígito = antes de 2000.
    assert validate_curp(_with_check_digit("GODE000229HDFRRNA"))  # 29/02/2000: bisiesto
    with pytest.raises(ValueError):
        validate_curp(_with_check_digit("GODE000229HDFRRN0"))  # 29/02/1900: no existe


def test_mexico_pack() -> None:
    pack = get_country_pack()
    assert pack.code == "mx"
    assert pack.retention_years == 5
    assert pack.patient_fields["curp"](synthetic_curp(rng).lower())


@pytest.mark.parametrize("raw, clean", [("1234567", "1234567"), (" 12345678 ", "12345678")])
def test_professional_id_accepts_7_or_8_digits(raw: str, clean: str) -> None:
    assert get_country_pack().professional_id(raw) == clean


@pytest.mark.parametrize("raw", ["123456", "123456789", "12A4567", "1234 567"])
def test_professional_id_rejects_other_shapes(raw: str) -> None:
    with pytest.raises(ValueError):
        get_country_pack().professional_id(raw)
