from unittest import mock

import pytest
from django.db import OperationalError
from django.test import Client

pytestmark = pytest.mark.django_db


def test_health_ok(client: Client) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}
    assert "no-cache" in response["Cache-Control"]


def test_health_reports_database_down_without_leaking_details(client: Client) -> None:
    with mock.patch("config.views.connection") as conn:
        conn.cursor.side_effect = OperationalError("password=hunter2 host=db")
        response = client.get("/health")
    assert response.status_code == 503
    assert response.json() == {"status": "error", "database": "error"}
    assert b"hunter2" not in response.content


def test_health_only_allows_safe_methods(client: Client) -> None:
    assert client.head("/health").status_code == 200
    assert client.post("/health").status_code == 405
