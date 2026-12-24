"""Fábricas con datos sintéticos (Faker es_MX). Nunca datos reales de pacientes."""

from collections.abc import Callable
from typing import Any

import pytest
from django.test import Client
from faker import Faker

from apps.accounts.models import User
from apps.orgs.models import Membership, Organization, Role

PASSWORD = "clave-sintetica-de-prueba-123"  # nosec B105
fake = Faker("es_MX")


@pytest.fixture(autouse=True)
def _audit_anchor(settings: Any, tmp_path_factory: Any) -> None:
    """Cada prueba con su propia ancla de bitácora: la base se reinicia entre pruebas, el archivo no.
    Fuera de tmp_path, que algunas pruebas revisan que quede vacío."""
    settings.AUDITORIA_ANCLA = str(tmp_path_factory.mktemp("ancla") / "bitacora.ancla")


@pytest.fixture
def make_org(db: None) -> Callable[..., Organization]:
    def make(**kwargs: Any) -> Organization:
        return Organization.objects.create(name=kwargs.pop("name", fake.company()), **kwargs)

    return make


@pytest.fixture
def make_member(db: None) -> Callable[..., User]:
    def make(org: Organization, role: str = Role.ADMIN) -> User:
        user = User.objects.create_user(fake.unique.email(), PASSWORD, full_name=fake.name())
        Membership.unscoped.create(organization=org, user=user, role=role)
        return user

    return make


@pytest.fixture
def login_as(db: None) -> Callable[[User], Client]:
    def make(user: User) -> Client:
        client = Client()
        client.force_login(user)
        return client

    return make


def post(client: Client, url: str, data: Any = None, method: str = "post") -> Any:
    return getattr(client, method)(url, data or {}, content_type="application/json")


def make_bundle(password: str = PASSWORD) -> tuple[dict[str, Any], str]:
    """Lo que hace el navegador al dar de alta a alguien.

    Devuelve (paquete para el servidor, llave de recuperación)."""
    from django.conf import settings

    from apps.crypto.keys import build_user_bundle

    bundle, secrets = build_user_bundle(password, settings.KDF_OPSLIMIT, settings.KDF_MEMLIMIT)
    return bundle, secrets["recuperacion"]


def database_contains(needle: str) -> list[str]:
    """Tablas y columnas donde aparece `needle` en claro. Recorre TODA la base (SQLite o
    PostgreSQL), así que sirve para la prueba canario de cualquier fase."""
    from django.db import connection

    raw = needle.encode()
    found = []
    with connection.cursor() as cursor:
        for table in connection.introspection.table_names():
            cursor.execute(f"SELECT * FROM {connection.ops.quote_name(table)}")  # noqa: S608  # nosec B608
            columns = [c[0] for c in cursor.description]
            for row in cursor.fetchall():
                for column, value in zip(columns, row, strict=True):
                    data = (
                        value.encode()
                        if isinstance(value, str)
                        else bytes(value)
                        if isinstance(value, bytes | memoryview)
                        else str(value).encode()
                    )
                    if raw in data:
                        found.append(f"{table}.{column}")
    return found
