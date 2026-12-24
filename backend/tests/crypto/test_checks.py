from collections.abc import Callable
from unittest import mock

import pytest
from django.db import DatabaseError
from django.test import override_settings

from apps.accounts.models import TOTPDevice, User
from apps.crypto import services
from apps.crypto.checks import master_key_matches_data
from apps.orgs.models import Organization

pytestmark = pytest.mark.django_db
DB = ["default"]


def test_no_data_no_error() -> None:
    assert master_key_matches_data(None) == []  # sin `databases` no toca la base
    assert master_key_matches_data(None, databases=DB) == []


def test_detects_a_different_master_key(
    make_org: Callable[..., Organization], make_member: Callable[..., User]
) -> None:
    org = make_org()
    TOTPDevice.create_for(make_member(org))
    services.ensure_org_key(org)
    assert master_key_matches_data(None, databases=DB) == []
    with override_settings(MASTER_KEY=bytes(32)):  # como si se hubiera generado otra
        errors = master_key_matches_data(None, databases=DB)
    assert [e.id for e in errors] == ["monali.E002"]
    assert "respaldo" in errors[0].msg


def test_before_the_first_migration_it_stays_quiet() -> None:
    with mock.patch("apps.crypto.checks.OrgKey.unscoped") as manager:
        manager.exclude.side_effect = DatabaseError("no existe la tabla")
        assert master_key_matches_data(None, databases=DB) == []
