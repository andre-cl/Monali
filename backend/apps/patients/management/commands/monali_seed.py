import hashlib
import json
import random
import uuid
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from functools import partial
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import transaction
from django.db.models import Max
from django.utils import timezone
from django.utils.translation import gettext as _

from apps.accounts.models import User
from apps.assessments.models import Result
from apps.audit.services import record
from apps.core_country import get_country_pack
from apps.crypto import keys, services
from apps.crypto.master import encrypt_server
from apps.finance.models import Expense
from apps.orgs.models import Location, Membership, Organization, Role, Room
from apps.orgs.scope import activate
from apps.patients.models import Patient
from apps.patients.services import mark_attended, set_data
from apps.records import client
from apps.records.models import Note, PatientTask, Record, RecordEntry, RecordPatient, Section
from apps.scheduling import services as scheduling
from apps.scheduling.models import (
    Appointment,
    AppointmentType,
    AvailabilityException,
    AvailabilityRule,
    BookingRequest,
    Payment,
)
from apps.scheduling.services import FOLIO_ALPHABET, THERAPIST_ROLES, BookingError, book, free_slots
from apps.templates_engine.models import TemplateVersion

if TYPE_CHECKING:
    from faker import Faker


# Claves CIE comunes en psicoterapia, para el widget de diagnósticos del panel (fase 11g). Las
# CIE-10 son de expedientes «viejos» (sin versión); las CIE-11 llevan su URI, como pide su
# licencia, tomadas de la tabulación de la OMS incluida en content/cie/.
CIE11_URI = "http://id.who.int/icd/release/11/mms/"
DIAGNOSES = [
    {"codigo": "F41.1", "descripcion": "Trastorno de ansiedad generalizada"},
    {"codigo": "F32.1", "descripcion": "Episodio depresivo moderado"},
    {"codigo": "F43.2", "descripcion": "Trastornos de adaptación"},
    {"codigo": "F41.0", "descripcion": "Trastorno de pánico"},
] + [
    {"codigo": code, "descripcion": text, "version": "cie11", "uri": CIE11_URI + entity}
    for code, text, entity in (
        ("6B00", "Trastorno de ansiedad generalizada", "1712535455"),
        ("6A70.1", "Trastorno depresivo de episodio único, moderado, sin síntomas psicóticos", "399670840"),
        ("6A71", "Trastorno depresivo recurrente", "1194756772"),
        ("6B01", "Trastorno de pánico", "56162827"),
        ("6B04", "Trastorno de ansiedad social", "2062286624"),
        ("6B40", "Trastorno de estrés postraumático", "2070699808"),
        ("6B43", "Trastorno de adaptación", "264310751"),
        ("6B20", "Trastorno obsesivo-compulsivo", "1582741816"),
    )
]
ANXIETY = {"F41.1", "F41.0", "6B00", "6B01", "6B04"}  # llevan GAD-7
TRAUMA = {"6B40"}  # lleva PCL-5
# Respuestas y puntajes verificados a mano (no hay calificador en Python).
VECTORS = settings.REPO_DIR / "spec" / "assessment-vectors.json"
MEDICATION = [
    "Sertralina 50 mg, una vez al día",
    "Escitalopram 10 mg, una vez al día",
    "Fluoxetina 20 mg, por la mañana",
    "Clonazepam 0.5 mg, solo si hay crisis",
    "Quetiapina 25 mg, por la noche",
]
KINSHIP = ["madre", "padre", "pareja", "hermana", "hermano", "hija", "hijo", "amiga"]


class Command(BaseCommand):
    help = "Crea pacientes SINTÉTICOS (Faker es_MX) para probar. Nunca uses datos reales."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--pacientes", type=int, default=20)
        parser.add_argument("--notas", type=int, default=6, help="Notas por expediente.")
        parser.add_argument("--semilla", type=int, default=None, help="Para repetir los mismos datos.")
        parser.add_argument(
            "--terapeutas",
            type=int,
            default=1,
            help="Terapeutas con agenda: el primero que ya exista y los demás sintéticos.",
        )
        parser.add_argument("--desde", type=date.fromisoformat, help="AAAA-MM-DD: citas diarias desde aquí…")
        parser.add_argument("--hasta", type=date.fromisoformat, help="…hasta aquí (incluido).")
        parser.add_argument(
            "--cada-hora",
            action="store_true",
            help="Una cita por hora de 9 a 18 en el rango (sin rango: de hoy a 30 días).",
        )
        parser.add_argument(
            "--si-en-produccion",
            action="store_true",
            help="Permite correrlo con DEBUG apagado (mezclarías datos falsos con reales).",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        if not settings.DEBUG and not options["si_en_produccion"]:
            raise CommandError(
                _("Esto es producción (DEBUG apagado). Usa --si-en-produccion si de verdad quieres.")
            )
        span = (options["desde"], options["hasta"])
        if (span[0] is None) != (span[1] is None) or (span[0] and span[0] > span[1]):
            raise CommandError(_("Usa --desde y --hasta juntos, con desde antes que hasta."))
        org = Organization.objects.order_by("id").first()
        if org is None:
            raise CommandError(_("Primero crea la organización con monali_init."))
        try:
            from faker import Faker  # solo en desarrollo: la imagen de Docker no la trae
        except ImportError as exc:
            raise CommandError(
                _("monali_seed necesita Faker, que solo se instala para desarrollo (uv sync en backend/).")
            ) from exc
        fake = Faker("es_MX")
        fake.seed_instance(options["semilla"])
        rng = random.Random(options["semilla"])  # noqa: S311  # nosec B311  # datos falsos, no criptografía
        pack = get_country_pack()
        now = timezone.now()
        created: list[Patient] = []
        for _i in range(options["pacientes"]):
            patient = Patient(organization=org)
            # La mayoría vienen de hace 1 a 3 años; unos pocos son nuevos de las últimas 8 semanas.
            patient.created_at = now - timedelta(
                days=rng.uniform(1, 56) if rng.random() < 0.15 else rng.uniform(370, 1100)
            )
            set_data(
                patient,
                {
                    "nombres": fake.first_name(),
                    "apellidos": f"{fake.last_name()} {fake.last_name()}",
                    "fecha_nacimiento": fake.date_of_birth(minimum_age=5, maximum_age=90).isoformat(),
                    "sexo": rng.choice(["F", "M"]),
                    "telefono": fake.msisdn()[:10],
                    "email": "" if rng.random() < 0.1 else fake.free_email(),
                    "domicilio": "" if rng.random() < 0.1 else fake.address().replace("\n", ", "),
                    # .example es un dominio reservado: nunca lleva a ningún lado.
                    "liga": f"https://videollamada.example/{rng.getrandbits(40):010x}"
                    if rng.random() < 0.3
                    else "",
                    "pais": pack.fake_patient_fields(rng),
                },
            )
            patient.save()
            record("pacientes.alta", organization_id=org.pk, obj=patient, data={"sintetico": True})
            created.append(patient)
        self.stdout.write(_("Se crearon %(n)s pacientes sintéticos.") % {"n": len(created)})
        self._records(org, created, fake, rng, notes=options["notas"])
        self._agenda(
            org,
            created,
            span if span[0] else None,
            rng,
            fake,
            every_hour=options["cada_hora"],
            therapists=options["terapeutas"],
        )

    def _records(
        self, org: Organization, patients: list[Patient], fake: "Faker", rng: random.Random, *, notes: int = 1
    ) -> None:
        """Un expediente por paciente con historia, diagnósticos, secciones, notas, una tarea y
        pruebas, cifrado como lo haría el navegador.

        Solo en modo estándar (el servidor tiene la llave de organización) y si hay un
        administrador con llaves, que es a quien se le entregan."""
        admin = Membership.unscoped.filter(
            organization=org, role=Role.ADMIN, user__keys__isnull=False
        ).first()
        if org.encryption != Organization.Encryption.STANDARD or admin is None:
            self.stdout.write(_("Sin expedientes: hace falta modo estándar y un administrador con llaves."))
            return
        org_key_id = services.ensure_org_key(org).key_id
        org_key = services.org_key_for_server(org)
        public = bytes(admin.user.keys.public_key)
        # La última versión de cada plantilla incluida; post_migrate siempre las carga.
        latest = {
            v.template.key: v
            for v in TemplateVersion.objects.filter(template__organization__isnull=True)
            .select_related("template")
            .order_by("version")
        }
        cases: dict[str, list[dict[str, Any]]] = {}
        for case in json.loads(VECTORS.read_text())["casos"]:
            cases.setdefault(case["prueba"], []).append(case)
        now = timezone.now()
        with activate(org.pk):
            for i, patient in enumerate(patients):
                record_key = keys.random_key()
                clinic = org.patient_ownership == Organization.Ownership.CLINIC
                body = client.new_record(
                    record_key,
                    {admin.user_id: public},
                    org_key=org_key if clinic else None,
                    org_key_id=org_key_id if clinic else None,
                )
                uid = uuid.UUID(body["record_uid"])
                org_env = keys.b64d(body["copia_org"]) if body["copia_org"] else None
                key = services.store_client_record_key(
                    org, record_uid=uid, org_env=org_env, grants=body["entregas"]
                )
                rec = Record.objects.create(organization=org, uid=uid, owner_id=admin.user_id)
                record("expedientes.alta", organization_id=org.pk, obj=rec, data={"sintetico": True})
                RecordPatient.objects.create(organization=org, record=rec, patient=patient)
                section = partial(self._section, rec, record_key, key.key_id, admin.user_id)
                section(
                    Section.HISTORIA,
                    {"motivo": fake.sentence(nb_words=8), "antecedentes": fake.paragraph(nb_sentences=3)},
                )
                # Uno por expediente; cada tercero, uno más, y cada séptimo, otro: así hay un «más frecuente».
                dx = [DIAGNOSES[i % len(DIAGNOSES)]]
                dx += [DIAGNOSES[(i + 1) % len(DIAGNOSES)]] if i % 3 == 0 else []
                dx += [DIAGNOSES[(i + 5) % len(DIAGNOSES)]] if i % 7 == 0 else []
                section(Section.DIAGNOSTICOS, {"diagnosticos": dx, "texto": ""})
                section(
                    Section.CONTACTOS,
                    {"texto": f"{fake.name()} ({rng.choice(KINSHIP)}): {fake.msisdn()[:10]}"},
                )
                if rng.random() < 0.4:
                    section(
                        Section.MEDICACION, {"texto": "\n".join(f"- {m}" for m in rng.sample(MEDICATION, 2))}
                    )
                if rng.random() < 0.6:
                    section(Section.SIGUIENTE_SESION, {"texto": fake.sentence(nb_words=10)})
                age = (now - patient.created_at).days
                # La de hoy y las anteriores, repartidas desde su alta hasta un año; con alerta solo
                # algunas de uno de cada diez expedientes. Borradores, como en un consultorio real:
                # pocos (cada décima nota de uno de cada cien expedientes) y de las últimas dos
                # semanas. Reglas fijas: las pruebas cuentan.
                plan = [(now, i == 0, True)]
                for k in range(1, notes):
                    draft = i % 100 == 0 and k % 10 == 0
                    days = rng.uniform(0, min(14, age)) if draft else rng.uniform(1, max(1, min(365, age)))
                    plan.append((now - timedelta(days=days), k % 10 == 5 and i % 10 == 0, not draft))
                plan.sort(key=lambda p: p[0])
                for n, (when, risk, signed) in enumerate(plan):
                    kind = (
                        "primera_vez" if n == 0 else rng.choice(["soap", "soap", "birp", "dap", "narrativa"])
                    )
                    self._note(
                        rec,
                        latest[kind],
                        record_key,
                        key.key_id,
                        admin.user_id,
                        fake,
                        rng,
                        risk=risk,
                        when=when,
                        signed=signed,
                    )
                self._task(rec, record_key, key.key_id, admin.user_id, fake)
                # Evolución del panel (fase 11g): una serie que casi siempre baja.
                codes = {d["codigo"] for d in dx}
                for test, applied, wanted in (
                    ("phq9", (90, 60, 30, 0), True),
                    ("gad7", (60, 30, 0), bool(codes & ANXIETY)),
                    ("pcl5", (60, 0), bool(codes & TRAUMA)),
                ):
                    if wanted:
                        series = self._series(
                            cases[test], [d for d in applied if d <= age], rng, risk=test == "phq9" and i == 0
                        )
                        for days_ago, case in series:
                            self._assessment(
                                rec, latest[test], record_key, key.key_id, admin.user_id, case, days_ago
                            )
        self.stdout.write(_("Se crearon %(n)s expedientes sintéticos.") % {"n": len(patients)})

    def _section(
        self, rec: Record, record_key: bytes, key_id: str, author_id: int, section: str, data: dict[str, Any]
    ) -> None:
        """Versión 1 de una sección, cifrada como en el navegador."""
        body = client.encrypt_section(record_key, key_id, rec.uid, section, 1, data)
        RecordEntry.objects.create(
            organization=rec.organization,
            record=rec,
            section=section,
            version=1,
            env=keys.b64d(body["sobre"]),
            author_id=author_id,
        )
        record("expedientes.seccion", organization_id=rec.organization_id, obj=rec, data={"seccion": section})

    def _note(
        self,
        rec: Record,
        version: TemplateVersion,
        record_key: bytes,
        key_id: str,
        author_id: int,
        fake: "Faker",
        rng: random.Random,
        *,
        risk: bool,
        when: datetime,
        signed: bool = True,
    ) -> None:
        """Nota del día `when` con la plantilla `version` (firmada o borrador; alerta si `risk`),
        cifrada como en el navegador. Los campos sí/no de las incluidas son el riesgo suicida."""
        values: dict[str, Any] = {}
        for field in version.definition["campos"]:
            if field["tipo"] == "si_no":
                values[field["id"]] = risk
            elif field["tipo"] == "escala":
                values[field["id"]] = rng.randint(field["min"], field["max"])
            else:
                values[field["id"]] = fake.paragraph(nb_sentences=2)
        note_uid = uuid.uuid4()
        body = client.encrypt_note(
            record_key,
            key_id,
            rec.uid,
            note_uid,
            1,
            version.definition,
            values,
            template_id=version.template_id,
            template_version=version.version,
            complete=signed,
        )
        sealed = keys.b64d(body["sobre"])
        if not signed:
            Note.objects.create(
                organization=rec.organization,
                uid=note_uid,
                record=rec,
                author_id=author_id,
                template_version=version,
                rev=1,
                env=sealed,
                has_alert=body["con_alerta"],
                created_at=when,
                updated_at=when,
            )
            record(
                "notas.borrador",
                organization_id=rec.organization_id,
                obj=rec,
                data={"nota": str(note_uid), "rev": 1},
            )
            return
        signed_at = when
        Note.objects.create(
            organization=rec.organization,
            uid=note_uid,
            record=rec,
            author_id=author_id,
            template_version=version,
            rev=1,
            env=sealed,
            has_alert=body["con_alerta"],
            signed_at=signed_at,
            env_sha256=hashlib.sha256(sealed).hexdigest(),
            created_at=signed_at,
            updated_at=signed_at,
        )
        # Igual que al firmar por la API: la nota firmada es la última atención (NOM-004).
        mark_attended(rec.links.values("patient_id"), signed_at)
        record(
            "notas.firmada",
            organization_id=rec.organization_id,
            obj=rec,
            data={"nota": str(note_uid), "sha256": hashlib.sha256(sealed).hexdigest()},
        )

    def _task(self, rec: Record, record_key: bytes, key_id: str, author_id: int, fake: "Faker") -> None:
        """Una tarea para el paciente, cifrada como en el navegador."""
        task_uid = uuid.uuid4()
        task = client.encrypt_task(record_key, key_id, rec.uid, task_uid, 1, fake.sentence(nb_words=6))
        PatientTask.objects.create(
            organization=rec.organization,
            uid=task_uid,
            record=rec,
            author_id=author_id,
            rev=1,
            env=keys.b64d(task["sobre"]),
            due_date=timezone.localdate() + timedelta(days=7),
        )

    def _series(
        self, cases: list[dict[str, Any]], days: list[int], rng: random.Random, *, risk: bool
    ) -> list[tuple[int, dict[str, Any]]]:
        """Un caso sin alerta por fecha, del puntaje más alto al más bajo (uno de cada cinco
        empeora). Con `risk`, el último es un caso con alerta."""
        calm = [c for c in cases if not c["esperado"]["alertas"]]
        picked = sorted(
            rng.sample(calm, len(days)), key=lambda c: -c["esperado"]["escalas"]["total"]["puntaje"]
        )
        if rng.random() < 0.2:
            picked.reverse()
        if risk:
            picked[-1] = rng.choice([c for c in cases if c["esperado"]["alertas"]])
        return list(zip(days, picked, strict=True))

    def _assessment(
        self,
        rec: Record,
        version: TemplateVersion,
        record_key: bytes,
        key_id: str,
        author_id: int,
        case: dict[str, Any],
        days_ago: int,
    ) -> None:
        """Una prueba aplicada en sesión hace `days_ago` días, con las respuestas y puntajes de un
        caso de spec/assessment-vectors.json, cifrada como en el navegador."""
        data = {
            "respuestas": case["respuestas"],
            "puntajes": case["esperado"]["escalas"],
            "alertas": case["esperado"]["alertas"],
        }
        result_uid = uuid.uuid4()
        body = client.encrypt_result(
            record_key,
            key_id,
            rec.uid,
            result_uid,
            data,
            template_id=version.template_id,
            template_version=version.version,
        )
        Result.objects.create(
            organization=rec.organization,
            uid=result_uid,
            record=rec,
            template_version=version,
            env=keys.b64d(body["sobre"]),
            has_alert=body["con_alerta"],
            author_id=author_id,
            applied_at=timezone.now() - timedelta(days=days_ago),
        )
        record(
            "pruebas.aplicar",
            organization_id=rec.organization_id,
            obj=rec,
            data={"resultado": str(result_uid), "prueba": version.template.key, "version": version.version},
        )

    def _agenda(
        self,
        org: Organization,
        patients: list[Patient],
        span: tuple[date, date] | None,
        rng: random.Random,
        fake: "Faker",
        *,
        every_hour: bool = False,
        therapists: int = 1,
    ) -> None:
        """Salas, tipos de cita, horarios L-V de 9 a 18, una cita por paciente la semana que viene,
        unas hoy y el historial: el rango pedido o, sin él, 8 semanas atrás y 4 adelante."""
        members = self._therapists(org, fake, therapists)
        if not members:
            return
        kinds = [
            AppointmentType.unscoped.get_or_create(
                organization=org,
                name=name,
                defaults={
                    "duration_minutes": minutes,
                    "price": Decimal(price),
                    "color": color,
                    "modality": modality,
                },
            )[0]
            for name, minutes, price, color, modality in (
                (_("Sesión individual"), 50, "800", "#6A3FB0", AppointmentType.Modality.PRESENCIAL),
                (_("Primera consulta"), 60, "1000", "#2F7D6D", AppointmentType.Modality.PRESENCIAL),
                (_("Sesión en línea"), 50, "700", "#2F5DA8", AppointmentType.Modality.EN_LINEA),
                (_("Terapia de pareja"), 80, "1200", "#B0533F", AppointmentType.Modality.AMBAS),
            )
        ]
        tz = ZoneInfo(org.time_zone)
        now = timezone.now()
        today = now.astimezone(tz).date()
        rooms = self._rooms(org)
        for member in members:
            self._hours(org, member, today)
        member, kind, room = members[0], kinds[0], rooms[0]
        monday = today + timedelta(days=7 - today.weekday())
        slots = [
            datetime.combine(monday + timedelta(days=d), time(h), tz) for d in range(5) for h in range(9, 17)
        ]
        # Hoy, para ver «Mi día»: lo que ya pasó, completado; lo que falta, confirmado.
        today_slots = [datetime.combine(today, time(h), tz) for h in (9, 10, 12, 13, 15, 16, 17)]
        plan = [(p, s, Appointment.Status.SOLICITADA) for p, s in zip(patients, slots, strict=False)]
        plan += [
            (p, s, Appointment.Status.COMPLETADA if s < now else Appointment.Status.CONFIRMADA)
            for p, s in zip(patients, today_slots, strict=False)
        ]
        booked = self._book_plan(org, member, kind, room, plan)
        self.stdout.write(_("Se agendaron %(n)s citas sintéticas.") % {"n": booked})
        if span:  # el rango pedido abre también los días sin horario
            spans = [(span, every_hour, True)]
        else:
            future = (
                (today, today + timedelta(days=30))
                if every_hour
                else (today + timedelta(days=1), today + timedelta(days=28))
            )
            spans = [
                ((today - timedelta(days=56), today - timedelta(days=1)), False, False),
                (future, every_hour, every_hour),
            ]
        for days, hourly, open_closed in spans:
            self._daily(
                org, patients, members, kinds, rooms, days, rng, every_hour=hourly, open_closed=open_closed
            )
        self._finance(org, member, spans[0][0][0], rng)
        self._requests(org, member, kind, today, rng, fake)

    def _requests(
        self,
        org: Organization,
        member: Membership,
        kind: AppointmentType,
        today: date,
        rng: random.Random,
        fake: "Faker",
    ) -> None:
        """Cinco solicitudes de la página pública, pendientes en huecos libres de las próximas dos
        semanas: más de las 3 que muestra la campana. Sin `request_booking`, que avisaría al contacto."""
        free = free_slots(org, member.user_id, kind, today + timedelta(days=1), today + timedelta(days=14))
        # Al menos 2 h entre una y otra: dos solicitudes no se pisan el hueco.
        starts: list[datetime] = []
        for start in rng.sample(free, len(free)):
            if len(starts) < 5 and all(abs(start - s) >= timedelta(hours=2) for s in starts):
                starts.append(start)
        for start in sorted(starts):
            req = BookingRequest(
                organization=org,
                therapist=member.user,
                type=kind,
                start=start,
                end=start + timedelta(minutes=kind.duration_minutes),
                folio="".join(rng.choice(FOLIO_ALPHABET) for _k in range(8)),
                created_at=timezone.now() - timedelta(hours=rng.uniform(1, 72)),
            )
            contact = {
                "nombres": fake.first_name(),
                "apellidos": f"{fake.last_name()} {fake.last_name()}",
                # .example es un dominio reservado: nunca lleva a ningún lado.
                "email": f"paciente.{rng.getrandbits(24):06x}@correo.example",
                "telefono": fake.msisdn()[:10],
            }
            req.contact_env = encrypt_server(
                json.dumps(contact, ensure_ascii=False).encode(), scheduling._contact_context(req)
            )
            req.save()
            record("agenda.solicitud", organization_id=org.pk, obj=req, data={"sintetico": True})
        self.stdout.write(_("Se crearon %(n)s solicitudes de cita sintéticas.") % {"n": len(starts)})

    def _therapists(self, org: Organization, fake: "Faker", count: int) -> list[Membership]:
        """El primer terapeuta que ya exista y, si se piden más, terapeutas sintéticos sin
        contraseña (no entran; solo llenan la agenda)."""
        first = Membership.unscoped.filter(organization=org, role__in=THERAPIST_ROLES).order_by("id").first()
        if first is None:
            return []
        members = [first]
        for _k in range(count - 1):
            user = User.objects.create_user(
                f"{fake.unique.user_name()}@monali.example", None, full_name=fake.name()
            )
            member = Membership.unscoped.create(organization=org, user=user, role=Role.TERAPEUTA)
            record("miembros.alta", organization_id=org.pk, obj=member, data={"sintetico": True})
            members.append(member)
        return members

    def _rooms(self, org: Organization) -> list[Room]:
        """Dos consultorios con tres salas, si aún no los hay."""
        for location_name, names in (
            (_("Consultorio Centro"), (_("Sala 1"), _("Sala 2"))),
            (_("Consultorio Sur"), (_("Sala 3"),)),
        ):
            location, _new = Location.unscoped.get_or_create(organization=org, name=location_name)
            for name in names:
                Room.unscoped.get_or_create(organization=org, location=location, name=name)
        return list(Room.unscoped.filter(organization=org).order_by("id"))

    def _hours(self, org: Organization, member: Membership, today: date) -> None:
        """Horario L-V de 9 a 18 del terapeuta, si aún no lo tiene."""
        if not AvailabilityRule.unscoped.filter(organization=org, therapist_id=member.user_id).exists():
            AvailabilityRule.unscoped.bulk_create(
                AvailabilityRule(
                    organization=org,
                    therapist_id=member.user_id,
                    weekday=d,
                    start_time=time(9),
                    end_time=time(18),
                )
                for d in {*range(5), today.weekday()}  # fin de semana: también hoy, para «Mi día»
            )

    def _book_plan(
        self,
        org: Organization,
        member: Membership,
        kind: AppointmentType,
        room: Room,
        plan: list[tuple[Patient, datetime, Appointment.Status]],
    ) -> int:
        """Agenda cada (paciente, inicio, estado) del plan; devuelve cuántas citas entraron."""
        booked = 0
        for patient, start, status in plan:
            try:
                book(
                    org,
                    therapist=member.user,
                    patient=patient,
                    type=kind,
                    room=room,
                    start=start,
                    created_by=member.user,
                    status=status,
                )
                booked += 1
            except BookingError:  # pragma: no cover  # huecos libres de una agenda nueva
                continue
        return booked

    def _finance(self, org: Organization, member: Membership, start: date, rng: random.Random) -> None:
        """Pagos (fase 11c): de las completadas, completo, anticipo y resto, solo anticipo (queda
        saldo) o nada (pendiente); anticipos retenidos de algunas faltas y anticipos de citas
        futuras confirmadas. El primero, anulado. Gastos mensuales desde `start` y de una vez."""
        first = number = Payment.unscoped.filter(organization=org).aggregate(n=Max("number"))["n"] or 0
        now = timezone.now()
        status = Appointment.Status
        appts = Appointment.unscoped.filter(
            organization=org, status__in=[status.COMPLETADA, status.NO_ASISTIO, status.CONFIRMADA]
        ).select_related("type")
        for appt in appts.order_by("start"):
            price = appt.price or appt.type.price  # solo la completada lo congela
            half = (price / 2).quantize(Decimal("0.01"))
            if appt.status == status.COMPLETADA:
                plan = rng.choices(["pago", "anticipo+pago", "anticipo", ""], [50, 15, 10, 25])[0]
            elif appt.status == status.NO_ASISTIO:
                plan = "anticipo" if rng.random() < 1 / 3 else ""
            else:
                plan = "anticipo" if appt.start > now and rng.random() < 0.3 else ""
            rows = []
            if plan.startswith("anticipo"):
                before = appt.start - timedelta(days=rng.randint(1, 3), hours=rng.randint(0, 8))
                rows.append((half, Payment.Kind.ANTICIPO, min(before, now)))
            if plan == "pago":
                rows.append((price, Payment.Kind.PAGO, min(appt.end, now)))  # la de hoy puede seguir en curso
            if plan == "anticipo+pago":
                rows.append((price - half, Payment.Kind.PAGO, min(appt.end, now)))
            for amount, kind, paid_at in rows:
                number += 1
                Payment.unscoped.create(
                    organization=org,
                    appointment=appt,
                    number=number,
                    amount=amount,
                    kind=kind,
                    # efectivo, transferencia, tarjeta, otro
                    method=rng.choices(Payment.Method.values, [35, 40, 20, 5])[0],
                    paid_at=paid_at,
                    created_by=member.user,
                    voided_at=paid_at if number == first + 1 else None,  # el primero, anulado
                )
        expenses = (
            (_("Renta del consultorio"), Expense.Category.RENTA, Decimal("6500"), True),
            (_("Luz, agua e internet"), Expense.Category.SERVICIOS, Decimal("1200"), True),
            (_("Honorarios del contador"), Expense.Category.HONORARIOS, Decimal("1500"), True),
            (_("Material de oficina"), Expense.Category.MATERIAL, Decimal("450"), False),
            (_("Pago de impuestos"), Expense.Category.IMPUESTOS, Decimal("2300"), False),
        )
        for concept, category, amount, monthly in expenses:
            Expense.unscoped.create(
                organization=org,
                concept=concept,
                category=category,
                amount=amount,
                date=start,
                monthly=monthly,
                created_by=member.user,
            )
        self.stdout.write(
            _("Se registraron %(n)s pagos y %(g)s gastos sintéticos.")
            % {"n": number - first, "g": len(expenses)}
        )

    def _daily(
        self,
        org: Organization,
        patients: list[Patient],
        members: list[Membership],
        kinds: list[AppointmentType],
        rooms: list[Room],
        span: tuple[date, date],
        rng: random.Random,
        *,
        every_hour: bool = False,
        open_closed: bool = True,
    ) -> None:
        """De 3 a 5 citas por terapeuta cada día del rango (con `every_hour`, una por hora de 9 a
        18), con tipo y sala al azar; si la sala choca, la siguiente, y si ninguna, la siguiente
        hora. Ya pasadas: casi todas completadas, algunas faltas y cancelaciones. Con `open_closed`,
        los días sin horario (fin de semana) se abren con una excepción «extra», sin tocar el L-V."""
        tz = ZoneInfo(org.time_zone)
        now = timezone.now()
        # Una por hora no cabe con la de pareja (80 min): se pisaría con la siguiente.
        usable = [k for k in kinds if k.duration_minutes <= 60] if every_hour else kinds
        booked = 0
        with transaction.atomic():
            for member in members:
                open_days = set(
                    AvailabilityRule.unscoped.filter(
                        organization=org, therapist_id=member.user_id
                    ).values_list("weekday", flat=True)
                )
                day = span[0]
                while day <= span[1]:
                    if day.weekday() not in open_days:
                        if not open_closed:
                            day += timedelta(days=1)
                            continue
                        AvailabilityException.unscoped.create(
                            organization=org,
                            therapist_id=member.user_id,
                            start=datetime.combine(day, time(9), tz),
                            end=datetime.combine(day, time(18), tz),
                            kind=AvailabilityException.Kind.EXTRA,
                        )
                    # La de las 17:00 termina antes de las 18:00, el cierre del horario.
                    wanted, hours = (
                        (9, list(range(9, 18)))
                        if every_hour
                        else (rng.randint(3, 5), rng.sample(range(9, 18), 9))
                    )
                    for hour in hours:
                        if wanted == 0:
                            break
                        start = datetime.combine(day, time(hour), tz)
                        # individual, primera consulta, en línea, pareja (sin pareja, la última, en cada hora)
                        kind = rng.choices(usable, [6, 1, 3, 1][: len(usable)])[0]
                        options: list[Room | None] = (
                            []
                            if kind.modality == AppointmentType.Modality.EN_LINEA
                            else rng.sample(rooms, len(rooms))
                        )
                        if kind.modality != AppointmentType.Modality.PRESENCIAL:
                            options.append(None)
                        for room in options:
                            try:
                                book(
                                    org,
                                    therapist=member.user,
                                    patient=rng.choice(patients),
                                    type=kind,
                                    room=room,
                                    start=start,
                                    created_by=member.user,
                                    status=self._status(start, now, rng),
                                )
                                break
                            except BookingError:
                                continue
                        else:
                            continue  # nada cupo a esta hora: se toma la siguiente
                        wanted -= 1
                        booked += 1
                    day += timedelta(days=1)
        self.stdout.write(_("Se agendaron %(n)s citas diarias sintéticas.") % {"n": booked})

    def _status(self, start: datetime, now: datetime, rng: random.Random) -> str:
        """Ya pasada: casi siempre completada, a veces falta o se canceló. Futura: casi siempre
        confirmada, a veces solo solicitada o cancelada."""
        s = Appointment.Status
        if start < now:
            return rng.choices([s.COMPLETADA, s.NO_ASISTIO, s.CANCELADA], [80, 10, 10])[0]
        return rng.choices([s.CONFIRMADA, s.SOLICITADA, s.CANCELADA], [70, 25, 5])[0]
