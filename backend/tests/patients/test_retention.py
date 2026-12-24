from collections.abc import Callable
from datetime import datetime, timedelta

import pytest
from django.core.management import call_command
from django.utils import timezone

from apps.audit.models import AuditEvent
from apps.orgs.models import Organization
from apps.patients.models import Patient
from apps.patients.services import retention_ends, set_data

pytestmark = pytest.mark.django_db
NOW = timezone.now()


def _patient(
    org: Organization, attended: datetime | None, blocked: bool = False, archived: bool = False
) -> Patient:
    patient = Patient(organization=org, created_at=NOW - timedelta(days=4000), last_attended_at=attended)
    set_data(patient, {"nombres": "A", "apellidos": "B"})
    patient.blocked_at = NOW if blocked else None
    patient.archived_at = NOW if archived else None
    patient.save()
    return patient


def test_retention_counts_from_last_attention(make_org: Callable[..., Organization]) -> None:
    org = make_org()
    patient = _patient(org, attended=datetime(2020, 2, 29, tzinfo=NOW.tzinfo))
    assert retention_ends(patient, org).date().isoformat() == "2025-02-28"  # 5 años (país), sin 29/feb
    org.retention_years = 10
    assert retention_ends(patient, org).year == 2030
    never = _patient(org, attended=None)
    assert retention_ends(never, org) == never.created_at.replace(year=never.created_at.year + 10)


def test_only_expired_blocked_patients_are_deleted(
    make_org: Callable[..., Organization], capsys: object
) -> None:
    org = make_org()
    old = NOW - timedelta(days=6 * 366)
    expired = _patient(org, attended=old, blocked=True)
    recent_blocked = _patient(org, attended=NOW - timedelta(days=30), blocked=True)
    archived_old = _patient(org, attended=old, archived=True)  # archivado nunca se borra
    active_old = _patient(org, attended=old)

    call_command("monali_suprimir_vencidos", "--simular")
    assert Patient.unscoped.filter(pk=expired.pk).exists()

    call_command("monali_suprimir_vencidos")
    remaining = set(Patient.unscoped.values_list("pk", flat=True))
    assert remaining == {recent_blocked.pk, archived_old.pk, active_old.pk}
    event = AuditEvent.objects.get(action="pacientes.suprimido")
    assert (event.object_id, event.organization_id) == (str(expired.pk), org.pk)
