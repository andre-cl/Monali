import pytest
from django.core.exceptions import ImproperlyConfigured

from config.env import Env


def test_reads_present_values() -> None:
    env = Env({"A": "x", "B": "true", "C": "a, b ,c"})
    assert env.str("A", "desc A") == "x"
    assert env.bool("B", "desc B") is True
    assert env.list("C", "desc C") == ["a", "b", "c"]
    env.validate()


def test_defaults_are_used_when_missing() -> None:
    env = Env({})
    assert env.str("A", "desc", default="d") == "d"
    assert env.bool("B", "desc", default=False) is False
    assert env.list("C", "desc", default=["x"]) == ["x"]
    env.validate()


def test_reports_every_missing_variable_at_once() -> None:
    env = Env({})
    env.str("MONALI_SECRET_KEY", "clave secreta de Django")
    env.list("MONALI_ALLOWED_HOSTS", "dominios permitidos")
    with pytest.raises(ImproperlyConfigured) as exc:
        env.validate()
    message = str(exc.value)
    assert "MONALI_SECRET_KEY" in message
    assert "clave secreta de Django" in message
    assert "MONALI_ALLOWED_HOSTS" in message


def test_empty_string_counts_as_missing() -> None:
    env = Env({"A": "  "})
    env.str("A", "desc")
    with pytest.raises(ImproperlyConfigured, match="A"):
        env.validate()


@pytest.mark.parametrize("raw", ["quizá", "2", "si"])
def test_invalid_bool_is_reported(raw: str) -> None:
    env = Env({"MONALI_DEBUG": raw})
    env.bool("MONALI_DEBUG", "modo depuración", default=False)
    with pytest.raises(ImproperlyConfigured, match="MONALI_DEBUG"):
        env.validate()


@pytest.mark.parametrize(("raw", "expected"), [("1", True), ("yes", True), ("False", False), ("0", False)])
def test_bool_parsing(raw: str, expected: bool) -> None:
    assert Env({"X": raw}).bool("X", "desc") is expected


def test_int_values() -> None:
    env = Env({"A": "30"})
    assert env.int("A", "desc") == 30
    assert env.int("B", "desc", default=5) == 5
    env.validate()


@pytest.mark.parametrize("value", ["0", "-1", "diez"])
def test_int_rejects_non_positive(value: str) -> None:
    env = Env({"A": value})
    assert env.int("A", "minutos") is None
    with pytest.raises(ImproperlyConfigured, match="entero positivo"):
        env.validate()


def test_validate_keeps_errors_when_settings_are_imported_again() -> None:
    # Django reimporta prod.py si falla la primera vez, pero base.py queda en caché:
    # sus errores deben seguir ahí en la segunda validación, sin repetirse.
    env = Env({"A": "abc"})
    env.int("A", "desc")
    for _ in range(2):
        with pytest.raises(ImproperlyConfigured) as exc:
            env.validate()
        assert str(exc.value).count("A: 'abc'") == 1
