import pytest
from django.core.exceptions import ImproperlyConfigured

from config.env import database_from_url


def test_sqlite_enables_wal_foreign_keys_and_immediate_transactions() -> None:
    db = database_from_url("sqlite:////data/monali.sqlite3")
    assert db["ENGINE"] == "django.db.backends.sqlite3"
    assert db["NAME"] == "/data/monali.sqlite3"
    init = db["OPTIONS"]["init_command"]
    assert "journal_mode=WAL" in init
    assert "foreign_keys=ON" in init
    assert db["OPTIONS"]["transaction_mode"] == "IMMEDIATE"


def test_postgres() -> None:
    db = database_from_url("postgres://monali:secreto@db:5432/monali")
    assert db["ENGINE"] == "django.db.backends.postgresql"
    assert db["NAME"] == "monali"
    assert db["HOST"] == "db"
    assert db["PORT"] == 5432
    assert db["CONN_HEALTH_CHECKS"] is True


@pytest.mark.parametrize("url", ["mysql://u:p@h/db", "nada"])
def test_unsupported_scheme_is_rejected_clearly(url: str) -> None:
    with pytest.raises(ImproperlyConfigured, match="MONALI_DATABASE_URL"):
        database_from_url(url)
