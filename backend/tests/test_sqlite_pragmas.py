from pathlib import Path

import pytest
from django.db import connection
from django.db.backends.sqlite3.base import DatabaseWrapper

from config.env import database_from_url

pytestmark = [
    pytest.mark.skipif(connection.vendor != "sqlite", reason="solo aplica a SQLite"),
    pytest.mark.django_db,
]


def test_new_connection_has_wal_and_foreign_keys(tmp_path: Path) -> None:
    settings = database_from_url(f"sqlite:///{tmp_path / 'pragmas.sqlite3'}")
    settings.update(TIME_ZONE=None, AUTOCOMMIT=True, CONN_MAX_AGE=0)
    wrapper = DatabaseWrapper(settings, alias="pragmas")
    try:
        with wrapper.cursor() as cursor:
            cursor.execute("PRAGMA journal_mode")
            assert cursor.fetchone()[0] == "wal"
            cursor.execute("PRAGMA foreign_keys")
            assert cursor.fetchone()[0] == 1
            cursor.execute("PRAGMA busy_timeout")
            assert cursor.fetchone()[0] == 5000
    finally:
        wrapper.close()
