import hashlib
import importlib
import json
from pathlib import Path
from typing import Any

import pytest
from django.apps import apps as django_apps
from django.core.management import CommandError, call_command
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.audit.services import GENESIS, broken_event, record
from apps.audit.triggers import create_sql, drop_sql

pytestmark = pytest.mark.django_db


def _without_triggers(sql: str, params: list[Any]) -> None:
    """Simula a alguien con acceso directo a la base que quita los triggers."""
    with connection.cursor() as cursor:
        for statement in drop_sql(connection.vendor):
            cursor.execute(statement)
        cursor.execute(sql, params)
        for statement in create_sql(connection.vendor):
            cursor.execute(statement)


def test_each_event_chains_the_previous_hash() -> None:
    first = record("prueba.uno", data={"a": 1})
    second = record("prueba.dos")
    assert first.prev_hash == GENESIS
    assert second.prev_hash == first.hash
    assert len(second.hash) == 64
    assert str(second) == f"{second.pk} prueba.dos"
    assert broken_event() is None


def test_update_is_blocked_by_the_database() -> None:
    event = record("prueba.uno")
    with pytest.raises(DatabaseError), transaction.atomic():
        AuditEvent.objects.filter(pk=event.pk).update(action="otra")


def test_delete_is_blocked_by_the_database() -> None:
    event = record("prueba.uno")
    with pytest.raises(DatabaseError), transaction.atomic():
        AuditEvent.objects.filter(pk=event.pk).delete()


def test_model_save_and_delete_refuse_existing_rows() -> None:
    event = record("prueba.uno")
    with pytest.raises(ValueError, match="solo inserción"):
        event.save()
    with pytest.raises(ValueError, match="solo inserción"):
        event.delete()


def test_tampering_breaks_the_chain() -> None:
    record("prueba.uno")
    target = record("prueba.dos", data={"monto": 1})
    record("prueba.tres")
    _without_triggers("UPDATE audit_auditevent SET data = %s WHERE id = %s", ['{"monto": 2}', target.pk])
    assert broken_event() == target.pk


def test_deleting_a_middle_row_breaks_the_chain() -> None:
    record("prueba.uno")
    middle = record("prueba.dos")
    last = record("prueba.tres")
    _without_triggers("DELETE FROM audit_auditevent WHERE id = %s", [middle.pk])
    assert broken_event() == last.pk


def test_verify_command_ok_and_failure() -> None:
    record("prueba.uno")
    target = record("prueba.dos")
    call_command("monali_verify_audit")
    _without_triggers("UPDATE audit_auditevent SET action = %s WHERE id = %s", ["falsa", target.pk])
    with pytest.raises(CommandError, match=str(target.pk)):
        call_command("monali_verify_audit")


# --- Revisión fases 1-3, MEDIA-1: quien escribe en la base no puede reescribir ni truncar ---


def _plain_sha256(event: AuditEvent, prev: str) -> str:
    """Lo que puede calcular quien tiene la base pero no la llave maestra."""
    payload = {
        "created_at": event.created_at.isoformat(),
        "actor_id": event.actor_id,
        "organization_id": event.organization_id,
        "action": event.action,
        "object_type": event.object_type,
        "object_id": event.object_id,
        "ip": event.ip,
        "data": event.data,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256((prev + canonical).encode()).hexdigest()


def test_rewrite_with_recomputed_hashes_is_detected() -> None:
    record("prueba.uno")
    target = record("prueba.dos", data={"monto": 1})
    last = record("prueba.tres")
    target.data = {"monto": 2}
    new_hash = _plain_sha256(target, target.prev_hash)
    last_hash = _plain_sha256(last, new_hash)
    _without_triggers(
        "UPDATE audit_auditevent SET data = %s, hash = %s WHERE id = %s",
        ['{"monto": 2}', new_hash, target.pk],
    )
    _without_triggers(
        "UPDATE audit_auditevent SET prev_hash = %s, hash = %s WHERE id = %s", [new_hash, last_hash, last.pk]
    )
    assert broken_event() == target.pk


def test_tail_truncation_is_detected_with_the_anchor(
    django_capture_on_commit_callbacks: Any, settings: Any, tmp_path: Path
) -> None:
    settings.AUDITORIA_ANCLA = str(tmp_path / "ancla")
    with django_capture_on_commit_callbacks(execute=True):
        record("prueba.uno")
        last = record("prueba.dos")
    assert (tmp_path / "ancla").read_text() == f"{last.pk} {last.hash}\n"
    assert broken_event() is None
    _without_triggers("DELETE FROM audit_auditevent WHERE id = %s", [last.pk])
    assert broken_event() == last.pk


def test_unreadable_or_unwritable_anchor_never_breaks_a_request(
    django_capture_on_commit_callbacks: Any, settings: Any, tmp_path: Path, caplog: Any
) -> None:
    settings.AUDITORIA_ANCLA = str(tmp_path / "no-existe" / "ancla")
    with django_capture_on_commit_callbacks(execute=True):
        record("prueba.uno")
    assert "ancla" in caplog.text
    assert broken_event() is None  # sin ancla no hay con qué comparar el final
    (tmp_path / "ancla").write_text("basura\n")
    settings.AUDITORIA_ANCLA = str(tmp_path / "ancla")
    assert broken_event() == 0  # un ancla ilegible también es una alteración


_MIGRATION = importlib.import_module("apps.audit.migrations.0003_hmac")


class _Editor:
    """Lo único que la migración usa del schema editor (el de SQLite no abre dentro de atomic)."""

    connection = connection

    def execute(self, sql: str) -> None:
        with connection.cursor() as cursor:
            cursor.execute(sql)


def _old_chain(tampered: bool) -> str:
    events, prev = [], GENESIS
    for action in ["prueba.uno", "prueba.dos"]:
        event = AuditEvent(action=action, data={}, prev_hash=prev, created_at=timezone.now())
        event.hash = _plain_sha256(event, prev)
        events.append(event)
        prev = event.hash
    if tampered:
        events[1].action = "otra"
    AuditEvent.objects.bulk_create(events)
    return prev


def test_migration_rehashes_an_intact_chain_and_back() -> None:
    old_last = _old_chain(tampered=False)
    [operation] = _MIGRATION.Migration.operations
    forward, backward = operation.code, operation.reverse_code
    forward(django_apps, _Editor())
    assert broken_event() is None
    backward(django_apps, _Editor())
    assert AuditEvent.objects.order_by("id").values_list("hash", flat=True).last() == old_last


def test_migration_refuses_a_tampered_chain() -> None:
    _old_chain(tampered=True)
    forward = _MIGRATION.Migration.operations[0].code
    with pytest.raises(RuntimeError, match="alterada en el evento"):
        forward(django_apps, _Editor())
