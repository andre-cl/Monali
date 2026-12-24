"""Puerta de salida: dos reservas simultáneas del mismo hueco, solo una gana (SQLite y PostgreSQL).

Hilos de verdad con conexiones separadas, así que los datos deben estar confirmados
(`transactional_db`). Al terminar, pytest-django vacía la base con DELETE o TRUNCATE, y los
triggers de solo inserción (bitácora, plantillas, notas, consentimientos, resultados de pruebas)
no lo permiten: el fixture los quita justo antes de vaciar y los vuelve a crear después.
"""

import threading
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from django.db import connection, connections

from apps.accounts.models import User
from apps.assessments import triggers as result_triggers
from apps.audit import triggers as audit_triggers
from apps.orgs.models import Organization
from apps.records import triggers as record_triggers
from apps.scheduling.models import Appointment
from apps.scheduling.services import BookingError, book
from tests.scheduling.conftest import book_kwargs, local, make_agenda

_TEMPLATES = ("templates_engine_templateversion", "plantilla_version")


def _run(statements: list[str]) -> None:
    with connection.cursor() as cursor:
        for statement in statements:
            cursor.execute(statement)


def _all(
    fn_audit: Callable[..., list[str]],
    fn_records: Callable[[str], list[str]],
    fn_results: Callable[[str], list[str]],
) -> list[str]:
    vendor = connection.vendor
    return fn_audit(vendor) + fn_audit(vendor, *_TEMPLATES) + fn_records(vendor) + fn_results(vendor)


def _records_create(vendor: str) -> list[str]:
    return (
        record_triggers.create_sql(vendor)
        + record_triggers.attachment_create_sql(vendor)
        + record_triggers.consent_create_sql(vendor)
    )


def _records_drop(vendor: str) -> list[str]:  # los de adjuntos usan una función de los de notas
    return (
        record_triggers.consent_drop_sql(vendor)
        + record_triggers.attachment_drop_sql(vendor)
        + record_triggers.drop_sql(vendor)
    )


@pytest.fixture
def _restore_insert_only_triggers(django_db_blocker: Any) -> Iterator[None]:
    yield  # se desmonta DESPUÉS del flush, cuando pytest-django ya bloqueó la base
    with django_db_blocker.unblock():
        _run(_all(audit_triggers.create_sql, _records_create, result_triggers.create_sql))


@pytest.fixture
def _drop_insert_only_triggers(transactional_db: None) -> Iterator[None]:
    yield  # se desmonta ANTES del flush
    _run(_all(audit_triggers.drop_sql, _records_drop, result_triggers.drop_sql))


@pytest.fixture
def committed_db(_restore_insert_only_triggers: None, _drop_insert_only_triggers: None) -> None:
    pass


@pytest.mark.parametrize("same_therapist", [True, False], ids=["mismo-terapeuta", "misma-sala"])
def test_two_simultaneous_bookings_only_one_wins(
    committed_db: None,
    make_org: Callable[..., Organization],
    make_member: Callable[..., User],
    same_therapist: bool,
) -> None:
    agenda = make_agenda(make_org(mode=Organization.Mode.MULTI), make_member)
    barrier = threading.Barrier(2)
    results: list[Any] = []

    def attempt(therapist: User, room: Any) -> None:
        try:
            barrier.wait()
            kwargs = book_kwargs(agenda, therapist=therapist, room=room, start=local(0, 10))
            results.append(book(agenda.org, **kwargs))
        except BookingError as exc:
            results.append(exc.code)
        finally:
            connections.close_all()  # cada hilo abre su conexión; hay que cerrarla

    # Mismo terapeuta en salas distintas, o dos terapeutas en la misma sala.
    rooms = [agenda.rooms[0], agenda.rooms[1 if same_therapist else 0]]
    people = [agenda.therapists[0], agenda.therapists[0 if same_therapist else 1]]
    threads = [threading.Thread(target=attempt, args=pair) for pair in zip(people, rooms, strict=True)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert len(results) == 2
    assert sum(isinstance(r, Appointment) for r in results) == 1
    assert [r for r in results if isinstance(r, str)] == ["terapeuta" if same_therapist else "consultorio"]
    assert Appointment.unscoped.count() == 1
