"""Días de descanso obligatorio (Ley Federal del Trabajo, art. 74)."""

from datetime import date, timedelta


def _nth_monday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(7 - first.weekday()) % 7 + 7 * (n - 1))


def holidays(year: int) -> set[date]:
    # shortcut: sin jornadas electorales (fecha variable); se bloquean a mano con una excepción.
    days = {
        date(year, 1, 1),
        _nth_monday(year, 2, 1),
        _nth_monday(year, 3, 3),
        date(year, 5, 1),
        date(year, 9, 16),
        _nth_monday(year, 11, 3),
        date(year, 12, 25),
    }
    if year % 6 == 2:  # transmisión del Poder Ejecutivo Federal (2024, 2030…)
        days.add(date(year, 10, 1))
    return days
