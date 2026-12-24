import sys
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
from django.core.management import CommandError, call_command
from django.test import override_settings
from django.utils import timezone

from apps.accounts.models import User
from apps.assessments.models import Result
from apps.audit.models import AuditEvent
from apps.country_mx.curp import validate_curp
from apps.crypto import services
from apps.crypto.models import RecordKeyGrant
from apps.finance.models import Expense
from apps.finance.summary import summary
from apps.notifications.models import Delivery
from apps.orgs.models import Location, Membership, Organization
from apps.orgs.scope import activate
from apps.patients.models import Patient
from apps.patients.services import get_data
from apps.records.models import Note, PatientTask, Record, RecordEntry
from apps.scheduling.models import Appointment, BookingRequest, Payment
from apps.scheduling.services import THERAPIST_ROLES, get_contact
from tests.conftest import make_bundle

pytestmark = pytest.mark.django_db


def test_refuses_without_an_organization() -> None:
    with override_settings(DEBUG=True), pytest.raises(CommandError, match="organización"):
        call_command("monali_seed")


def test_refuses_in_production_unless_forced(make_org: Callable[..., Organization]) -> None:
    make_org()
    with pytest.raises(CommandError, match="producción"):
        call_command("monali_seed")
    call_command("monali_seed", "--pacientes", "2", "--si-en-produccion")
    assert Patient.unscoped.count() == 2


def test_creates_valid_synthetic_patients(make_org: Callable[..., Organization]) -> None:
    org = make_org()
    with override_settings(DEBUG=True):
        call_command("monali_seed", "--pacientes", "5", "--semilla", "1")
    patients = list(Patient.unscoped.filter(organization=org))
    assert len(patients) == 5
    for patient in patients:
        data = get_data(patient)
        assert data["nombres"] and data["apellidos"]
        assert validate_curp(data["pais"]["curp"]) == data["pais"]["curp"]
    assert AuditEvent.objects.filter(action="pacientes.alta", data={"sintetico": True}).count() == 5


def test_seed_creates_encrypted_records_for_the_admin(
    make_org: Callable[..., Organization], make_member: Callable[..., User]
) -> None:
    org = make_org()
    admin = make_member(org)
    bundle, _recovery = make_bundle()
    services.register_user_keys(admin, bundle)
    with override_settings(DEBUG=True):
        call_command("monali_seed", "--pacientes", "3", "--semilla", "2")
    records = list(Record.unscoped.filter(organization=org))
    assert len(records) == 3
    grant = RecordKeyGrant.unscoped.get(record_key__record_uid=records[0].uid, user=admin)
    assert grant.env  # el admin puede abrir la llave desde su navegador
    assert RecordEntry.unscoped.filter(record=records[0], section="historia").exists()
    # Fase 4: una nota SOAP firmada por expediente (la primera con alerta) y una tarea.
    notes = Note.unscoped.filter(record__organization=org)
    assert notes.count() == 18 and not notes.filter(signed_at__isnull=True).exists()  # --notas: 6
    assert notes.filter(has_alert=True).values("record").distinct().count() == 1  # solo el primero
    assert PatientTask.unscoped.filter(record__organization=org).count() == 3
    # Fase 8b: PHQ-9 de hoy en cada expediente, y anteriores para la evolución del panel (fase 11g);
    # el más reciente del primero con alerta (r9 = 1).
    results = Result.unscoped.filter(record__organization=org)
    assert (
        results.filter(template_version__template__key="phq9", applied_at__date=timezone.localdate()).count()
        == 3
    )
    assert results.filter(has_alert=True).count() == 1
    assert results.filter(applied_at__lt=timezone.now() - timedelta(days=20)).exists()
    # Fase 11g: diagnósticos CIE en cada expediente, para el panel.
    assert RecordEntry.unscoped.filter(record__organization=org, section="diagnosticos").count() == 3
    assert {"phq9"} <= {r.template_version.template.key for r in results}
    # Fase 5: una cita por paciente la semana que viene, sin choques, y hoy para ver «Mi día».
    tz = ZoneInfo(org.time_zone)
    today = datetime.combine(timezone.now().astimezone(tz).date(), time(), tz)
    appts = Appointment.unscoped.filter(organization=org, therapist=admin)
    todays = appts.filter(start__gte=today, start__lt=today + timedelta(days=1))
    assert todays.count() == 3 and appts.count() > 6  # y el historial de 8 semanas atrás y 4 adelante
    for appt in todays:
        past = appt.start < timezone.now()
        assert appt.status == ("completada" if past else "confirmada")


def test_seed_spreads_many_notes_over_the_last_year(
    make_org: Callable[..., Organization], make_member: Callable[..., User]
) -> None:
    """Fase 14d: con --notas, un consultorio con historia (para medir el tablero y las listas)."""
    org = make_org()
    admin = make_member(org)
    bundle, _recovery = make_bundle()
    services.register_user_keys(admin, bundle)
    with override_settings(DEBUG=True):
        call_command("monali_seed", "--pacientes", "3", "--notas", "25", "--semilla", "3")
    notes = Note.unscoped.filter(record__organization=org)
    assert notes.count() == 75
    drafts = notes.filter(signed_at__isnull=True)
    # Borradores solo en uno de cada cien expedientes (aquí, el primero) y recientes.
    assert drafts.count() == 2
    assert drafts.values("record").distinct().count() == 1
    assert all(n.updated_at > timezone.now() - timedelta(days=14) for n in drafts)
    assert 1 <= notes.filter(has_alert=True).count() <= 7  # alerta solo en algunas
    signed = notes.filter(signed_at__isnull=False).order_by("signed_at")
    year_ago = timezone.now() - timedelta(days=366)
    assert signed.first().signed_at > year_ago  # type: ignore[union-attr]
    assert signed.last().signed_at - signed.first().signed_at > timedelta(days=30)  # type: ignore[union-attr]
    assert all(n.created_at == n.signed_at for n in signed)
    assert PatientTask.unscoped.filter(record__organization=org).count() == 3
    newest = signed.last()
    assert newest is not None
    patient = Patient.unscoped.get(record_links__record=newest.record)
    assert patient.last_attended_at == max(n.signed_at for n in signed.filter(record=newest.record))
    assert AuditEvent.objects.filter(action="notas.firmada").count() == 73
    assert AuditEvent.objects.filter(action="notas.borrador").count() == 2


def test_seed_skips_records_without_keys(
    make_org: Callable[..., Organization], capsys: pytest.CaptureFixture[str]
) -> None:
    make_org()
    with override_settings(DEBUG=True):
        call_command("monali_seed", "--pacientes", "1")
    assert "Sin expedientes" in capsys.readouterr().out
    assert not Record.unscoped.exists()


def test_explains_that_faker_is_dev_only(
    make_org: Callable[..., Organization], monkeypatch: pytest.MonkeyPatch
) -> None:
    make_org()
    monkeypatch.setitem(sys.modules, "faker", None)  # como en la imagen de Docker
    with override_settings(DEBUG=True), pytest.raises(CommandError, match="Faker"):
        call_command("monali_seed")


def test_seed_books_at_least_three_appointments_every_day_of_a_range(
    make_org: Callable[..., Organization], make_member: Callable[..., User]
) -> None:
    """Para ver el calendario lleno: de viernes a domingo, también el fin de semana."""
    org = make_org()
    admin = make_member(org)
    with override_settings(DEBUG=True):
        call_command(
            "monali_seed",
            "--pacientes",
            "3",
            "--semilla",
            "3",
            "--desde",
            "2026-01-02",
            "--hasta",
            "2026-01-04",
        )
    tz = ZoneInfo(org.time_zone)
    for day in (2, 3, 4):
        start = datetime(2026, 1, day, tzinfo=tz)
        appts = Appointment.unscoped.filter(
            organization=org, therapist=admin, start__gte=start, start__lt=start + timedelta(days=1)
        )
        assert 3 <= appts.count() <= 5
        assert {a.status for a in appts} <= {"completada", "no_asistio", "cancelada"}  # ya pasaron


def test_seed_refuses_a_backwards_range(make_org: Callable[..., Organization]) -> None:
    make_org()
    with override_settings(DEBUG=True), pytest.raises(CommandError, match="desde"):
        call_command("monali_seed", "--pacientes", "1", "--desde", "2027-01-02", "--hasta", "2027-01-01")


def test_seed_every_hour_fills_a_month_from_today(
    make_org: Callable[..., Organization], make_member: Callable[..., User]
) -> None:
    """--cada-hora: una cita por hora de 9:00 a 17:00 (la última termina antes de las 18:00),
    de hoy a 30 días, para que en dev Mi día y la agenda siempre tengan algo."""
    org = make_org()
    admin = make_member(org)
    with override_settings(DEBUG=True):
        call_command("monali_seed", "--pacientes", "3", "--semilla", "4", "--cada-hora")
    tz = ZoneInfo(org.time_zone)
    today = timezone.now().astimezone(tz).date()
    appts = Appointment.unscoped.filter(organization=org, therapist=admin)
    for offset in (0, 15, 30):
        start = datetime.combine(today + timedelta(days=offset), time(), tz)
        hours = sorted(
            a.start.astimezone(tz).hour
            for a in appts.filter(start__gte=start, start__lt=start + timedelta(days=1))
        )
        assert hours == list(range(9, 18))
    assert (
        not appts.filter(start__gte=datetime.combine(today + timedelta(days=31), time(), tz))
        .exclude(
            status="solicitada"  # las de la semana que viene del seed normal
        )
        .exists()
    )


def test_seed_finance_matches_a_hand_count(
    make_org: Callable[..., Organization], make_member: Callable[..., User]
) -> None:
    """Puerta de la fase 11: los agregados cuadran con sumas en Python sobre las filas del seed."""
    org = make_org()
    make_member(org)
    with override_settings(DEBUG=True):
        call_command(
            "monali_seed",
            "--pacientes",
            "4",
            "--semilla",
            "5",
            "--desde",
            "2026-10-01",
            "--hasta",
            "2026-10-31",
        )
    tz = ZoneInfo(org.time_zone)
    start, end = datetime(2026, 10, 1, tzinfo=tz), datetime(2026, 11, 1, tzinfo=tz)
    pagos = Payment.unscoped.filter(organization=org)
    assert pagos.filter(voided_at__isnull=False).exists()  # el seed incluye uno anulado
    cobrados = sum(p.amount for p in pagos if p.voided_at is None and start <= p.paid_at < end)
    completadas = Appointment.unscoped.filter(
        organization=org, status="completada", start__gte=start, start__lt=end
    )
    pendientes = sum(
        max(a.price - sum(p.amount for p in pagos if p.appointment_id == a.pk and p.voided_at is None), 0)
        for a in completadas
    )
    gastos = sum(
        g.amount  # el mensual empieza el 1 de octubre: cae una vez
        for g in Expense.unscoped.filter(organization=org)
        if g.monthly or date(2026, 10, 1) <= g.date < date(2026, 11, 1)
    )
    with activate(org.pk):
        out = summary(org, date(2026, 10, 1), date(2026, 11, 1))
    assert cobrados > 0 and pendientes > 0
    assert out["ingresos"] == {"cobrados": f"{cobrados:.2f}", "pendientes": f"{pendientes:.2f}"}
    assert out["gastos"] == f"{gastos:.2f}"
    assert out["citas"]["por_estado"]["completada"] == completadas.count()


def _seed_with_keys(
    make_org: Callable[..., Organization], make_member: Callable[..., User], *args: str
) -> tuple[Organization, User]:
    org = make_org()
    admin = make_member(org)
    bundle, _recovery = make_bundle()
    services.register_user_keys(admin, bundle)
    with override_settings(DEBUG=True):
        call_command("monali_seed", *args)
    return org, admin


def test_seed_spreads_appointments_over_rooms_types_and_statuses(
    make_org: Callable[..., Organization], make_member: Callable[..., User]
) -> None:
    """Un consultorio real: varias salas y tipos, en línea sin sala, 8 semanas atrás y 4 adelante,
    con faltas y cancelaciones."""
    org = make_org()
    make_member(org)
    with override_settings(DEBUG=True):
        call_command("monali_seed", "--pacientes", "8", "--semilla", "6")
    appts = Appointment.unscoped.filter(organization=org)
    assert Location.unscoped.filter(organization=org).count() == 2
    assert appts.exclude(room=None).values("room").distinct().count() >= 3
    assert appts.values("type").distinct().count() >= 3
    assert not appts.filter(type__modality="en_linea").exclude(room=None).exists()
    now = timezone.now()
    assert appts.filter(start__lt=now - timedelta(days=50)).exists()
    assert appts.filter(start__gt=now + timedelta(days=21)).exists()
    past = list(appts.filter(end__lt=now).values_list("status", flat=True))
    assert {"completada", "no_asistio", "cancelada"} <= set(past)
    assert past.count("completada") > len(past) / 2
    assert {"confirmada", "solicitada"} <= set(appts.filter(start__gt=now).values_list("status", flat=True))


def test_seed_one_therapist_by_default_or_as_many_as_asked(
    make_org: Callable[..., Organization], make_member: Callable[..., User]
) -> None:
    org = make_org()
    make_member(org)
    with override_settings(DEBUG=True):
        call_command("monali_seed", "--pacientes", "4", "--semilla", "7")
    assert Appointment.unscoped.filter(organization=org).values("therapist").distinct().count() == 1
    with override_settings(DEBUG=True):
        call_command("monali_seed", "--pacientes", "4", "--semilla", "8", "--terapeutas", "3")
    members = Membership.unscoped.filter(organization=org, role__in=THERAPIST_ROLES)
    assert members.count() == 3
    appts = Appointment.unscoped.filter(organization=org)
    assert all(appts.filter(therapist=m.user).exists() for m in members)
    # Salas ocupadas: dos terapeutas a la vez, cada quien en su sala.
    rooms = appts.exclude(room=None).exclude(status="cancelada")
    assert any(
        rooms.filter(start__lt=a.end, end__gt=a.start)
        .exclude(therapist=a.therapist)
        .exclude(room=a.room)
        .exists()
        for a in rooms[:200]
    )
    assert AuditEvent.objects.filter(action="miembros.alta", data={"sintetico": True}).count() == 2


def test_seed_payments_are_advance_partial_full_or_pending(
    make_org: Callable[..., Organization], make_member: Callable[..., User]
) -> None:
    org = make_org()
    make_member(org)
    with override_settings(DEBUG=True):
        call_command("monali_seed", "--pacientes", "8", "--semilla", "9")
    pagos = Payment.unscoped.filter(organization=org, voided_at=None)
    assert Payment.unscoped.filter(organization=org).exclude(voided_at=None).count() == 1
    anticipos = pagos.filter(kind="anticipo")
    assert any(p.paid_at < p.appointment.start for p in anticipos)
    paid: dict[str, list[Payment]] = {}
    for p in pagos:
        paid.setdefault(p.appointment.status, []).append(p)
    done = Appointment.unscoped.filter(organization=org, status="completada")
    kinds = [sorted(p.kind for p in pagos if p.appointment_id == a.pk) for a in done]
    assert ["pago"] in kinds and [] in kinds  # completo y pendiente
    assert ["anticipo"] in kinds  # parcial: queda saldo
    split = next(a for a, k in zip(done, kinds, strict=True) if k == ["anticipo", "pago"])
    assert sum(p.amount for p in pagos if p.appointment_id == split.pk) == split.price
    assert any(p.appointment.start > timezone.now() for p in anticipos)  # anticipo de una cita futura
    assert all(p.paid_at <= timezone.now() for p in pagos)
    assert Expense.unscoped.filter(organization=org).values("category").distinct().count() >= 4


def test_seed_fills_records_like_a_real_practice(
    make_org: Callable[..., Organization], make_member: Callable[..., User]
) -> None:
    org, _admin = _seed_with_keys(make_org, make_member, "--pacientes", "10", "--semilla", "10")
    entries = RecordEntry.unscoped.filter(record__organization=org)
    assert entries.filter(section="contactos_emergencia").count() == 10
    assert entries.filter(section="medicacion").exists()
    assert entries.filter(section="siguiente_sesion").exists()
    assert entries.filter(section="diagnosticos").count() == 10
    tests = set(
        Result.unscoped.filter(record__organization=org).values_list(
            "template_version__template__key", flat=True
        )
    )
    assert tests == {"phq9", "gad7", "pcl5"}
    notes = Note.unscoped.filter(record__organization=org)
    keys = set(notes.values_list("template_version__template__key", flat=True))
    assert "primera_vez" in keys and len(keys - {"primera_vez"}) >= 2
    for rec in Record.unscoped.filter(organization=org):  # la primera nota es la de primera vez
        first = notes.filter(record=rec).order_by("created_at").first()
        assert first is not None and first.template_version.template.key == "primera_vez"
    patients = Patient.unscoped.filter(organization=org)
    assert patients.filter(created_at__lt=timezone.now() - timedelta(days=300)).exists()


def test_seed_leaves_booking_requests_to_attend_without_sending_anything(
    make_org: Callable[..., Organization], make_member: Callable[..., User]
) -> None:
    """Más de 3 solicitudes pendientes, para ver la campana con «Ver más»; contacto cifrado y
    falso (.example), y sin avisos encolados: el seed no le escribe a nadie."""
    org = make_org()
    make_member(org)
    with override_settings(DEBUG=True):
        call_command("monali_seed", "--pacientes", "3", "--semilla", "6")
    pending = BookingRequest.unscoped.filter(organization=org, status=BookingRequest.Status.PENDIENTE)
    assert pending.count() >= 4
    for req in pending:
        assert req.start > timezone.now() and req.folio
        contact = get_contact(req)
        assert contact["nombres"] and contact["email"].endswith(".example")
    assert not Delivery.unscoped.filter(evento="solicitud_recibida").exists()
