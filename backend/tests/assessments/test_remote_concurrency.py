"""Fases 8c y 9c: dos envíos simultáneos del mismo link, solo uno gana (SQLite y PostgreSQL).

Sin `pytestmark = django_db`: ese marcador vacía la base después de que `committed_db` vuelve a
poner los triggers de solo inserción, y el vaciado falla (ver tests/scheduling/test_concurrency.py).
"""

import threading
import uuid
from typing import Any

from django.db import connections
from django.test import Client

from apps.assessments.models import Result
from apps.crypto import keys
from apps.records import client
from apps.records.models import Consent
from tests.assessments.test_remote import CALM, _token, setup
from tests.records.test_consent_links import _token as _consent_token
from tests.scheduling.test_concurrency import (  # fixtures
    _drop_insert_only_triggers,
    _restore_insert_only_triggers,
    committed_db,
)

__all__ = ["_drop_insert_only_triggers", "_restore_insert_only_triggers", "committed_db", "setup"]


def test_two_simultaneous_submissions_only_one_wins(committed_db: None, setup: Any) -> None:
    therapist, uid, key = setup
    token = _token(therapist, uid, key)
    barrier = threading.Barrier(2)
    codes: list[int] = []

    def attempt() -> None:
        try:
            http = Client()
            info = http.get(f"/api/p/{token}").json()
            body = client.seal_remote_result(
                keys.b64d(info["llave_publica"]), info["key_id"], uid, uuid.uuid4(), CALM
            )
            barrier.wait()
            codes.append(http.post(f"/api/p/{token}", body, content_type="application/json").status_code)
        finally:
            connections.close_all()  # cada hilo abre su conexión; hay que cerrarla

    threads = [threading.Thread(target=attempt) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert sorted(codes) == [200, 410]
    assert Result.unscoped.count() == 1


def test_two_simultaneous_consent_signatures_only_one_wins(committed_db: None, setup: Any) -> None:
    """Fase 9c: el mismo candado de used_at protege el consentimiento por link."""
    therapist, uid, key = setup
    token = _consent_token(therapist, uid, key)
    barrier = threading.Barrier(2)
    codes: list[int] = []

    def attempt() -> None:
        try:
            http = Client()
            info = http.get(f"/api/c/{token}").json()
            content = {"texto": "Acepto.", "nombre": "Ana", "trazo": None}
            body = client.seal_remote_consent(
                keys.b64d(info["llave_publica"]), info["key_id"], uid, uuid.uuid4(), content
            )
            barrier.wait()
            codes.append(http.post(f"/api/c/{token}", body, content_type="application/json").status_code)
        finally:
            connections.close_all()

    threads = [threading.Thread(target=attempt) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert sorted(codes) == [200, 410]
    assert Consent.unscoped.count() == 1
