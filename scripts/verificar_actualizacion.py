"""Tras actualizar una base vieja (scripts/upgrade-test.sh): ¿siguen abriendo los datos?

Revisa salud, login, los datos de cada paciente (capa del servidor) y, si hay expedientes, abre
la llave privada del admin con su contraseña como lo haría el navegador y descifra una sección y
una nota. Variables: las de Django más MONALI_INIT_PASSWORD y MONALI_UPGRADE_EMAIL.
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")

import django


def revisar(ok: object, mensaje: str) -> None:
    if not ok:
        sys.exit(f"verificar_actualizacion: {mensaje}")


def main() -> None:
    django.setup()
    # Después de setup(): los modelos necesitan las apps cargadas.
    from django.test import Client

    from apps.accounts.models import User
    from apps.crypto import envelope
    from apps.crypto.keys import PRIVATE_KEY_CONTEXT, WRAP, access_key, b64e, derive_master, subkey
    from apps.crypto.models import RecordKeyGrant, UserKeys
    from apps.patients.models import Patient
    from apps.patients.services import get_data
    from apps.records import client
    from apps.records.models import Note, RecordEntry

    password = os.environ["MONALI_INIT_PASSWORD"]
    user = User.objects.get(email=os.environ["MONALI_UPGRADE_EMAIL"])
    # Antes de la cripto (v0.1) la cuenta no tenía llaves y entraba con la contraseña tal cual.
    keys = UserKeys.objects.filter(user=user).first()
    master = derive_master(password, bytes(keys.kdf_salt), keys.kdf_ops, keys.kdf_mem) if keys else None

    web = Client(HTTP_HOST="localhost")
    health = web.get("/health")
    revisar(health.status_code == 200, f"/health respondió {health.status_code}")
    login = web.post(
        "/api/auth/login",
        {"email": user.email, "password": access_key(master) if master else password},
        content_type="application/json",
    )
    revisar(login.status_code == 200, f"el login respondió {login.status_code}: {login.content!r}")

    patients = list(Patient.unscoped.all())
    for patient in patients:
        revisar(get_data(patient)["nombres"], f"el paciente {patient.pk} abrió sin nombre")

    opened = 0
    grant = RecordKeyGrant.unscoped.filter(user=user).select_related("record_key").first()
    if grant is not None:
        if keys is None or master is None:
            sys.exit("verificar_actualizacion: hay llaves de expediente pero el admin no tiene llaves")
        private = envelope.decrypt(subkey(master, WRAP), bytes(keys.private_key_env), PRIVATE_KEY_CONTEXT)
        record_key = envelope.open_sealed(bytes(keys.public_key), private, bytes(grant.env))
        uid = grant.record_key.record_uid
        entry = RecordEntry.unscoped.filter(record__uid=uid).first()
        if entry is None:
            sys.exit("verificar_actualizacion: hay llave de expediente pero ninguna sección")
        client.decrypt_section(record_key, uid, entry.section, entry.version, b64e(bytes(entry.env)))
        opened += 1
        note = Note.unscoped.filter(record__uid=uid).first()
        if note is not None:
            client.decrypt_note(record_key, uid, note.uid, note.rev, b64e(bytes(note.env)))
            opened += 1
    revisar(not patients or grant, "hay pacientes pero el admin no tiene ninguna llave de expediente")
    print(f"verificado: salud, login, {len(patients)} pacientes y {opened} sobres clínicos abiertos")


if __name__ == "__main__":
    main()
