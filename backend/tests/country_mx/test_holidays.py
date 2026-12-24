from datetime import date

import pytest

from apps.core_country import get_country_pack

pytestmark = pytest.mark.django_db  # get_country_pack lee el país de la organización


def test_mandatory_rest_days_2026() -> None:
    assert get_country_pack().holidays(2026) == {
        date(2026, 1, 1),
        date(2026, 2, 2),  # primer lunes de febrero
        date(2026, 3, 16),  # tercer lunes de marzo
        date(2026, 5, 1),
        date(2026, 9, 16),
        date(2026, 11, 16),  # tercer lunes de noviembre
        date(2026, 12, 25),
    }


def test_change_of_president_only_every_six_years() -> None:
    assert date(2030, 10, 1) in get_country_pack().holidays(2030)
    assert date(2027, 10, 1) not in get_country_pack().holidays(2027)
