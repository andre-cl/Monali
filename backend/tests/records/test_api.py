"""Expedientes de punta a punta: el "navegador" (apps.records.client) cifra; el servidor guarda sobres."""

import uuid
from pathlib import Path
from typing import Any

import pytest
from django.conf import settings
from django.core.management import call_command
from django.db.models import signals
from django.test import override_settings

from apps.audit.models import AuditEvent
from apps.crypto import envelope as env
from apps.crypto import keys, services, signing
from apps.crypto.models import RecordKey
from apps.orgs.models import Organization, Role
from apps.orgs.permissions import MATRIX
from apps.patients.models import Patient
from apps.records import client
from apps.records.filetype import FileTypeError
from apps.records.models import Attachment, Record
from config.api import api
from tests.conftest import database_contains
from tests.records.conftest import Clinician, org_key_id

CANARY = "CANARIO-7731"
PDF = b"%PDF-1.7\n" + CANARY.encode() + b"\n%%EOF"


def _create(
    owner: Clinician, org: Organization, patients: list[Patient], **extra: Any
) -> tuple[uuid.UUID, bytes]:
    """Expediente nuevo como lo hace el navegador: llave al azar, copia de organización y entrega propia."""
    record_key = keys.random_key()
    org_key, key_id = owner.org_key()
    body = client.new_record(record_key, {owner.user.pk: owner.public}, org_key=org_key, org_key_id=key_id)
    response = owner.post("/api/expedientes", {"pacientes": [p.pk for p in patients], **body, **extra})
    assert response.status_code == 200, response.content
    return uuid.UUID(body["record_uid"]), record_key


def _write(who: Clinician, uid: uuid.UUID, record_key: bytes, section: str, version: int, data: Any) -> Any:
    latest = services.latest_record_key(uid)
    assert latest is not None
    body = client.encrypt_section(record_key, latest.key_id, uid, section, version, data)
    return who.post(f"/api/expedientes/{uid}/secciones/{section}", body)


def test_sections_roundtrip_versions_and_history(org: Organization, clinician: Any, patient: Any) -> None:
    therapist = clinician()
    uid, record_key = _create(therapist, org, [patient()])
    historia = {"motivo": "Ansiedad", "antecedentes": "Ninguno relevante"}
    assert _write(therapist, uid, record_key, "historia", 1, historia).json() == {"version": 1}
    assert (
        _write(therapist, uid, record_key, "historia", 1, historia).json()["code"] == "version"
    )  # ya existe
    _write(therapist, uid, record_key, "historia", 2, {**historia, "motivo": "Ansiedad y duelo"})
    consent = client.consent("aviso-2026-01", "Ana Prueba")
    _write(therapist, uid, record_key, "consentimientos", 1, [consent])

    detail = therapist.http.get(f"/api/expedientes/{uid}").json()
    latest = detail["secciones"]["historia"]
    opened = client.decrypt_section(record_key, uid, "historia", latest["version"], latest["sobre"])
    assert opened["motivo"] == "Ansiedad y duelo"
    history = therapist.http.get(f"/api/expedientes/{uid}/secciones/historia").json()
    assert [h["version"] for h in history] == [1, 2]  # nada se pisa (NOM-004)
    signed = detail["secciones"]["consentimientos"]
    assert client.decrypt_section(record_key, uid, "consentimientos", 1, signed["sobre"])[0]["aviso_version"]
    with pytest.raises(ValueError):
        client.consent("", "Ana")


def test_section_must_use_the_current_key(org: Organization, clinician: Any, patient: Any) -> None:
    therapist = clinician()
    uid, record_key = _create(therapist, org, [patient()])
    body = client.encrypt_section(record_key, "rec:otro:1", uid, "historia", 1, {})
    assert therapist.post(f"/api/expedientes/{uid}/secciones/historia", body).json()["code"] == "llave_vieja"
    bad = therapist.post(f"/api/expedientes/{uid}/secciones/historia", {"version": 1, "sobre": "AAAA"})
    assert bad.json()["code"] == "llaves"


def test_create_validations(org: Organization, clinician: Any, patient: Any) -> None:
    therapist, other = clinician(), clinician()
    org_key, key_id = therapist.org_key()
    p = patient()
    no_own_grant = client.new_record(
        keys.random_key(), {other.user.pk: other.public}, org_key=org_key, org_key_id=key_id
    )
    without_copy = client.new_record(keys.random_key(), {therapist.user.pk: therapist.public})
    valid = client.new_record(
        keys.random_key(), {therapist.user.pk: therapist.public}, org_key=org_key, org_key_id=key_id
    )
    cases = [
        ({"pacientes": [p.pk], **no_own_grant}, "llaves"),
        ({"pacientes": [p.pk], **without_copy}, "llaves"),  # la política es "clinic"
        ({"pacientes": [], **valid}, "pacientes"),
        ({"pacientes": [999999], **valid}, "pacientes"),
    ]
    for body, code in cases:
        response = therapist.post("/api/expedientes", body)
        assert (response.status_code, response.json()["code"]) == (400, code)
    Organization.objects.filter(pk=org.pk).update(patient_ownership=Organization.Ownership.THERAPIST)
    response = therapist.post("/api/expedientes", {"pacientes": [p.pk], **valid})
    assert response.json()["code"] == "llaves"  # "therapist": sin copia de organización
    assert therapist.post("/api/expedientes", {"pacientes": [p.pk], **without_copy}).status_code == 200


def test_one_individual_record_per_patient_and_therapist(
    org: Organization, clinician: Any, patient: Any
) -> None:
    therapist, colleague = clinician(), clinician()
    p, q = patient("Ana"), patient("Beto")
    _create(therapist, org, [p, q])  # uno de pareja previo no impide el individual
    _create(therapist, org, [p])
    org_key, key_id = therapist.org_key()
    again = client.new_record(
        keys.random_key(), {therapist.user.pk: therapist.public}, org_key=org_key, org_key_id=key_id
    )
    response = therapist.post("/api/expedientes", {"pacientes": [p.pk], **again})
    assert (response.status_code, response.json()["code"]) == (400, "duplicado")
    assert AuditEvent.objects.filter(action="expedientes.alta_duplicada").exists()
    _create(therapist, org, [p, q])  # pareja o familia: la excepción
    _create(colleague, org, [p])  # la regla es por terapeuta


def test_shared_case_and_interconsultation(org: Organization, clinician: Any, patient: Any) -> None:
    owner, colleague = clinician(), clinician()
    a, b = patient("Ana"), patient("Beto")
    uid, record_key = _create(owner, org, [a, b])  # terapia de pareja
    _write(owner, uid, record_key, "historia", 1, {"motivo": "Comunicación"})
    assert colleague.http.get(f"/api/expedientes/{uid}").status_code == 404  # sin entrega no existe
    assert AuditEvent.objects.filter(action="expedientes.acceso_denegado").exists()

    publics = {m["usuario"]: keys.b64d(m["publica"]) for m in owner.http.get("/api/crypto/publicas").json()}
    latest = services.latest_record_key(uid)
    assert latest is not None
    sealed = keys.b64e(env.seal(publics[colleague.user.pk], latest.key_id, record_key))
    assert (
        owner.post(
            f"/api/expedientes/{uid}/acceso", {"usuario": colleague.user.pk, "sobre": sealed}
        ).status_code
        == 200
    )
    assert colleague.record_keys(uid)[latest.key_id] == record_key
    # El responsable ve quién tiene acceso (para quitarlo); el colega no.
    assert owner.http.get(f"/api/expedientes/{uid}").json()["acceso"] == sorted(
        [owner.user.pk, colleague.user.pk]
    )
    assert colleague.http.get(f"/api/expedientes/{uid}").json()["acceso"] is None
    # Lo que verifica el navegador del colega: la entrega la firmó el servidor (estándar, sin
    # firma del cliente) y la firma cuadra con el sobre que recibió.
    mine = colleague.http.get(f"/api/expedientes/{uid}").json()["llaves"][0]
    message = signing.grant_message(mine["key_id"], colleague.user.pk, keys.b64d(mine["sobre"]))
    assert mine["firmado_por"] is None
    assert signing.verify(signing.server_sign_public(), message, keys.b64d(mine["firma"]))
    owner_entry = next(
        m for m in owner.http.get("/api/crypto/publicas").json() if m["usuario"] == owner.user.pk
    )
    assert owner_entry["huella"] == signing.fingerprint(keys.b64d(owner_entry["firma"]))
    assert owner_entry["nombre"] == owner.user.full_name
    listed = colleague.http.get(f"/api/expedientes?paciente={b.pk}").json()
    assert [r["uid"] for r in listed] == [str(uid)] and sorted(listed[0]["pacientes"]) == sorted([a.pk, b.pk])
    assert (
        owner.post(
            f"/api/expedientes/{uid}/acceso", {"usuario": colleague.user.pk, "sobre": "AAAA"}
        ).status_code
        == 400
    )


def test_supervisor_lists_only_what_was_shared_with_them(
    org: Organization, clinician: Any, patient: Any
) -> None:
    """Casos compartidos (fase 12g): el supervisor no ve la capa A; llega por la lista, que trae
    el nombre del responsable porque no puede consultar pacientes."""
    owner, supervisor = clinician(), clinician(Role.SUPERVISOR)
    shared, _key = _create(owner, org, [patient("Ana")])
    _create(owner, org, [patient("Beto")])  # no compartido: no aparece
    assert supervisor.http.get("/api/expedientes").json() == []
    latest = services.latest_record_key(shared)
    assert latest is not None
    sealed = keys.b64e(env.seal(supervisor.public, latest.key_id, _key))
    owner.post(f"/api/expedientes/{shared}/acceso", {"usuario": supervisor.user.pk, "sobre": sealed})
    listed = supervisor.http.get("/api/expedientes").json()
    assert [r["uid"] for r in listed] == [str(shared)]
    assert listed[0]["responsable"] == owner.user.pk
    assert listed[0]["responsable_nombre"] == owner.user.full_name
    assert listed[0]["propio"] is False
    assert all(r["propio"] for r in owner.http.get("/api/expedientes").json())
    assert supervisor.http.get(f"/api/pacientes/{listed[0]['pacientes'][0]}").status_code == 403


def test_records_of_one_patient_load_only_their_keys(org: Organization, clinician: Any, patient: Any) -> None:
    """Prueba de carga (14d): elegir los visibles cargaba a Python las llaves de todos mis expedientes."""
    owner = clinician()
    ana = patient("Ana")
    uid, _key = _create(owner, org, [ana])
    _create(owner, org, [patient("Beto")])
    _create(owner, org, [patient("Ceci")])
    loaded: list[RecordKey] = []

    def count(instance: RecordKey, **_kw: Any) -> None:
        loaded.append(instance)

    signals.post_init.connect(count, sender=RecordKey)
    try:
        listed = owner.http.get(f"/api/expedientes?paciente={ana.pk}").json()
    finally:
        signals.post_init.disconnect(count, sender=RecordKey)
    assert [r["uid"] for r in listed] == [str(uid)]
    assert len(loaded) == 1


def test_revoke_with_org_copy_rekeys_on_the_server(org: Organization, clinician: Any, patient: Any) -> None:
    owner, leaving = clinician(), clinician()
    uid, record_key = _create(owner, org, [patient()])
    latest = services.latest_record_key(uid)
    assert latest is not None
    sealed = keys.b64e(env.seal(leaving.public, latest.key_id, record_key))
    owner.post(f"/api/expedientes/{uid}/acceso", {"usuario": leaving.user.pk, "sobre": sealed})
    response = owner.http.delete(f"/api/expedientes/{uid}/acceso/{leaving.user.pk}")
    assert response.json() == {"version_llave": 2, "rotacion_pendiente": False}
    assert leaving.http.get(f"/api/expedientes/{uid}").status_code == 404
    new_keys = owner.record_keys(uid)
    assert len(new_keys) == 2 and new_keys[keys.record_key_id(uid, 2)] != record_key
    assert owner.http.delete(f"/api/expedientes/{uid}/acceso/{leaving.user.pk}").status_code == 404


def test_without_org_copy_writes_wait_for_the_client(org: Organization, clinician: Any, patient: Any) -> None:
    Organization.objects.filter(pk=org.pk).update(patient_ownership=Organization.Ownership.THERAPIST)
    owner, leaving = clinician(), clinician()
    record_key = keys.random_key()
    body = client.new_record(record_key, {owner.user.pk: owner.public, leaving.user.pk: leaving.public})
    uid = uuid.UUID(body["record_uid"])
    owner.post("/api/expedientes", {"pacientes": [patient().pk], **body})
    response = owner.http.delete(f"/api/expedientes/{uid}/acceso/{leaving.user.pk}")
    assert response.json() == {"version_llave": 1, "rotacion_pendiente": True}
    assert _write(owner, uid, record_key, "historia", 1, {}).json()["code"] == "rotacion_pendiente"

    new_key = keys.random_key()
    next_version = client.new_record(new_key, {owner.user.pk: owner.public}, record_uid=uid, version=2)
    rotated = owner.post(
        f"/api/expedientes/{uid}/llave", {k: next_version[k] for k in ("copia_org", "entregas")}
    )
    assert rotated.json()["version_llave"] == 2 and not rotated.json()["rotacion_pendiente"]
    assert _write(owner, uid, new_key, "historia", 1, {"motivo": "x"}).status_code == 200


def test_attachments(org: Organization, clinician: Any, patient: Any, tmp_path: Path) -> None:
    therapist = clinician()
    uid, record_key = _create(therapist, org, [patient()])
    latest = services.latest_record_key(uid)
    assert latest is not None
    with pytest.raises(FileTypeError):  # PDF renombrado como .jpg: el cliente no lo cifra
        client.encrypt_attachment(record_key, latest.key_id, uid, "informe.jpg", PDF)
    parts = client.encrypt_attachment(record_key, latest.key_id, uid, "informe.pdf", PDF)
    url = f"/api/expedientes/{uid}/adjuntos"
    form = {
        "adjunto_uid": parts["uid"],
        "meta": parts["meta"],
        "archivo": _file(parts["archivo"]),
        "firma": client.sign_attachment(therapist.private, uid, parts),
    }
    with override_settings(ADJUNTOS_DIR=str(tmp_path)):
        assert therapist.http.post(url, form).status_code == 200
        form["archivo"] = _file(parts["archivo"])
        assert therapist.http.post(url, form).json()["code"] == "adjunto"  # mismo uid
        downloaded = b"".join(therapist.http.get(f"{url}/{parts['uid']}").streaming_content)
        with override_settings(ADJUNTO_MAX_MB=0):  # tope = solo el margen del sobre
            large = client.encrypt_attachment(record_key, latest.key_id, uid, "b.pdf", PDF + b"0" * 4096)
            big = {**form, "adjunto_uid": large["uid"], "archivo": _file(large["archivo"])}
            response = therapist.http.post(url, big)
            assert (response.status_code, response.json()["code"]) == (413, "tamano")
        junk = {**form, "adjunto_uid": str(uuid.uuid4()), "archivo": _file(PDF)}
        assert therapist.http.post(url, junk).json()["code"] == "llaves"  # sin cifrar: se rechaza
    att_uid = uuid.UUID(parts["uid"])
    opened = env.decrypt(record_key, downloaded, client.attachment_context(uid, att_uid, "contenido"))
    assert opened == PDF
    assert therapist.http.get(f"{url}/{uuid.uuid4()}").status_code == 404


def _file(content: bytes) -> Any:
    from django.core.files.uploadedfile import SimpleUploadedFile

    return SimpleUploadedFile("cifrado.bin", content, content_type="application/octet-stream")


def test_canary_never_reaches_the_database_or_the_volume(
    org: Organization, clinician: Any, patient: Any, tmp_path: Path
) -> None:
    """Puerta de salida de la fase 3: CANARIO-7731 no aparece en claro ni en la base ni en el volumen."""
    therapist = clinician()
    uid, record_key = _create(therapist, org, [patient(CANARY)])
    written = [
        _write(therapist, uid, record_key, "historia", 1, {"motivo": CANARY, "antecedentes": CANARY}),
        _write(therapist, uid, record_key, "diagnosticos", 1, [{"codigo": "F41.1", "nota": CANARY}]),
    ]
    latest = services.latest_record_key(uid)
    assert latest is not None
    parts = client.encrypt_attachment(record_key, latest.key_id, uid, f"{CANARY}.pdf", PDF)
    parts["firma"] = client.sign_attachment(therapist.private, uid, parts)
    with override_settings(ADJUNTOS_DIR=str(tmp_path)):
        written.append(
            therapist.http.post(
                f"/api/expedientes/{uid}/adjuntos",
                {**parts, "adjunto_uid": parts["uid"], "archivo": _file(parts["archivo"])},
            )
        )
    # Si algo no se guardara, el canario no llegaría a la base y la prueba no probaría nada.
    assert [r.status_code for r in written] == [200, 200, 200]
    assert database_contains(CANARY) == []
    stored = [f.read_bytes() for f in tmp_path.rglob("*") if f.is_file()]
    assert stored and all(CANARY.encode() not in data for data in stored)


def test_blocked_patient_hides_the_record(org: Organization, clinician: Any, patient: Any) -> None:
    therapist = clinician(Role.ADMIN)
    p = patient()
    uid, _key = _create(therapist, org, [p])
    Patient.with_blocked.model.unscoped.filter(pk=p.pk).update(blocked_at="2026-01-01T00:00:00Z")
    assert therapist.http.get(f"/api/expedientes/{uid}").status_code == 404
    assert therapist.http.get("/api/expedientes").json() == []
    assert AuditEvent.objects.filter(action="expedientes.acceso_denegado").exists()


def test_receptionist_gets_403_on_every_clinical_endpoint(
    org: Organization, clinician: Any, patient: Any
) -> None:
    """Puerta de salida: recorre TODAS las rutas de /api/expedientes, /api/catalogos y /api/tablero."""
    therapist, receptionist = clinician(), clinician(Role.RECEPCIONISTA)
    uid, _key = _create(therapist, org, [patient()])
    operations = [
        (path, op)
        for bound in api._get_bound_routers()
        if bound.prefix.strip("/") in {"expedientes", "catalogos", "tablero"}
        for path, view in bound.path_operations.items()
        for op in view.operations
    ]
    assert len(operations) >= 10
    for path, op in operations:
        action = getattr(op.view_func, "_monali_permission").removeprefix("requires:")  # noqa: B009
        assert Role.RECEPCIONISTA not in MATRIX[action], path  # declarado así en la matriz
    # Y en la práctica: con cuerpos válidos, toda llamada da 403 antes de tocar nada.
    calls: list[tuple[str, str, dict[str, Any] | None]] = [
        ("get", "/api/expedientes", None),
        ("get", f"/api/expedientes/{uid}", None),
        ("get", f"/api/expedientes/{uid}/secciones/historia", None),
        ("post", f"/api/expedientes/{uid}/secciones/historia", {"version": 1, "sobre": "AAAA"}),
        ("post", "/api/expedientes", {"pacientes": [1], "record_uid": str(uuid.uuid4()), "entregas": {}}),
        ("post", f"/api/expedientes/{uid}/acceso", {"usuario": 1, "sobre": "AAAA"}),
        ("delete", f"/api/expedientes/{uid}/acceso/1", None),
        ("post", f"/api/expedientes/{uid}/llave", {"entregas": {}}),
        ("get", f"/api/expedientes/{uid}/adjuntos/{uuid.uuid4()}", None),
        ("get", "/api/catalogos/cie", None),
        ("get", "/api/crypto/publicas", None),
        ("get", f"/api/expedientes/{uid}/notas", None),
        (
            "put",
            f"/api/expedientes/{uid}/notas/{uuid.uuid4()}",
            {"rev": 1, "sobre": "AAAA", "plantilla": 1, "version_plantilla": 1, "con_alerta": False},
        ),
        ("post", f"/api/expedientes/{uid}/notas/{uuid.uuid4()}/firmar", {"rev": 1, "firma": "AAAA"}),
        ("delete", f"/api/expedientes/{uid}/notas/{uuid.uuid4()}", None),
        (
            "post",
            f"/api/expedientes/{uid}/notas/{uuid.uuid4()}/anexos",
            {"uid": str(uuid.uuid4()), "sobre": "AAAA"},
        ),
        ("get", f"/api/expedientes/{uid}/tareas", None),
        ("put", f"/api/expedientes/{uid}/tareas/{uuid.uuid4()}", {"rev": 1, "sobre": "AAAA"}),
        ("get", "/api/tablero", None),
    ]
    for method, url, body in calls:
        response = (
            receptionist.post(url, body, method)
            if body is not None
            else getattr(receptionist.http, method)(url)
        )
        assert response.status_code == 403, url


def test_cie_catalog_import_and_search(clinician: Any, tmp_path: Path) -> None:
    sample = Path(settings.BASE_DIR).parent / "spec" / "cie-sintetico.csv"
    call_command("monali_importar_cie", str(sample), "--edicion", "cie10")
    therapist = clinician()
    found = therapist.http.get("/api/catalogos/cie?q=ansiedad").json()
    assert [c["clave"] for c in found] == ["F41.1"]
    assert [c["clave"] for c in therapist.http.get("/api/catalogos/cie?q=f32").json()] == ["F32.0", "F32.1"]
    gad = therapist.http.get("/api/catalogos/cie?version=cie11&q=6B00").json()[0]
    assert gad["clave"] == "6B00" and gad["uri"].startswith("http://id.who.int/icd/release/11/mms/")
    known = {c["clave"] for c in therapist.http.get("/api/catalogos/cie").json()}
    assert client.check_diagnoses([{"codigo": "f41.1"}], known)
    with pytest.raises(ValueError, match="X99"):
        client.check_diagnoses([{"codigo": "X99"}], known)
    bad = tmp_path / "malo.csv"
    bad.write_text("codigo,texto\nA,B\n")
    from django.core.management import CommandError

    with pytest.raises(CommandError):
        call_command("monali_importar_cie", str(bad), "--edicion", "cie10")
    with pytest.raises(CommandError):
        call_command("monali_importar_cie", str(tmp_path / "no-existe.csv"), "--edicion", "cie10")


def test_suppressing_patients_removes_orphan_records_and_files(
    org: Organization, clinician: Any, patient: Any, tmp_path: Path, django_capture_on_commit_callbacks: Any
) -> None:
    therapist = clinician()
    alone, partner_a, partner_b = patient("Sola"), patient("Pareja A"), patient("Pareja B")
    solo_uid, solo_key = _create(therapist, org, [alone])
    shared_uid, _shared_key = _create(therapist, org, [partner_a, partner_b])
    latest = services.latest_record_key(solo_uid)
    assert latest is not None
    parts = client.encrypt_attachment(solo_key, latest.key_id, solo_uid, "a.pdf", PDF)
    parts["firma"] = client.sign_attachment(therapist.private, solo_uid, parts)
    with override_settings(ADJUNTOS_DIR=str(tmp_path)):
        therapist.http.post(
            f"/api/expedientes/{solo_uid}/adjuntos",
            {**parts, "adjunto_uid": parts["uid"], "archivo": _file(parts["archivo"])},
        )
        old = "2015-01-01T00:00:00Z"
        Patient.unscoped.filter(pk__in=[alone.pk, partner_a.pk]).update(blocked_at=old, last_attended_at=old)
        with django_capture_on_commit_callbacks(execute=True):  # los archivos se borran al confirmar
            call_command("monali_suprimir_vencidos")
    assert not Record.unscoped.filter(uid=solo_uid).exists()
    assert not RecordKey.unscoped.filter(record_uid=solo_uid).exists()
    assert not Attachment.unscoped.exists()
    assert not [f for f in tmp_path.rglob("*") if f.is_file()]  # el archivo cifrado también
    shared = Record.unscoped.get(uid=shared_uid)  # le queda un paciente: se conserva...
    assert shared.blocked_at is not None  # ...pero oculto: tiene datos de quien ejerció ARCO (H2)
    assert therapist.http.get(f"/api/expedientes/{shared_uid}").status_code == 404
    assert therapist.http.get("/api/expedientes").json() == []


def test_e2e_switch_blocks_writes_until_the_client_rotates(
    org: Organization, clinician: Any, patient: Any
) -> None:
    admin = clinician(Role.ADMIN)
    uid, record_key = _create(admin, org, [patient()])
    org_key, _ = admin.org_key()
    new, key_id = keys.random_key(), services.new_org_key_id(org)
    record = RecordKey.unscoped.get(record_uid=uid)
    context = keys.record_context(record.key_id)
    rewrap = env.encrypt(new, key_id, env.decrypt(org_key, bytes(record.org_env), context), context)
    services.switch_to_e2e(
        org, key_id=key_id, grants={admin.user.pk: env.seal(admin.public, key_id, new)},
        record_rewraps={record.pk: rewrap},
    )  # fmt: skip
    assert _write(admin, uid, record_key, "historia", 1, {}).json()["code"] == "rotacion_pendiente"
    new_record_key = keys.random_key()
    body = client.new_record(
        new_record_key,
        {admin.user.pk: admin.public},
        org_key=new,
        org_key_id=org_key_id(org),
        record_uid=uid,
        version=2,
        signer_private=admin.private,
    )
    url = f"/api/expedientes/{uid}/llave"
    unsigned = {k: body[k] for k in ("copia_org", "entregas")}
    assert admin.post(url, unsigned).json()["code"] == "llaves"  # en E2E la entrega va firmada
    assert admin.post(url, {k: body[k] for k in ("copia_org", "entregas", "firmas")}).status_code == 200
    assert _write(admin, uid, new_record_key, "historia", 1, {"motivo": "ok"}).status_code == 200


@pytest.mark.parametrize(
    "csv_text",
    [
        "clave,descripcion\nF41.1\n",  # fila corta
        "clave,descripcion\nF41.1,Uno\nf41.1,Dos\n",  # repetida tras mayúsculas
        "clave,descripcion\n" + "X" * 21 + ",Larga\n",
        "clave,descripcion\nF41.1," + "y" * 501 + "\n",
    ],
)
def test_cie_import_rejects_bad_rows_without_importing(db: None, tmp_path: Path, csv_text: str) -> None:
    from django.core.management import CommandError

    from apps.country_mx.models import CieCode

    path = tmp_path / "cie.csv"
    path.write_text(csv_text)
    with pytest.raises(CommandError, match="No se importó nada"):
        call_command("monali_importar_cie", str(path), "--edicion", "cie10")
    assert not CieCode.objects.filter(version="cie10").exists()  # la CIE-11 viene incluida


def test_receptionist_cannot_delete_the_example_once_it_has_a_clinical_record(
    org: Organization, clinician: Any, patient: Any
) -> None:
    """Revisión fases 1-3, BAJA-1: borrar al paciente de ejemplo borra su expediente clínico."""
    therapist, receptionist = clinician(), clinician(Role.RECEPCIONISTA)
    example = patient()
    example.is_example = True
    example.save()
    _create(therapist, org, [example])
    assert receptionist.post("/api/pacientes/ejemplo", method="delete").status_code == 403
    assert Record.unscoped.filter(organization=org).exists()
    assert therapist.post("/api/pacientes/ejemplo", method="delete").status_code == 200
    assert not Record.unscoped.filter(organization=org).exists()


def _share(owner: Clinician, to: Clinician, uid: uuid.UUID, record_key: bytes) -> None:
    latest = services.latest_record_key(uid)
    assert latest is not None
    sealed = keys.b64e(env.seal(to.public, latest.key_id, record_key))
    response = owner.post(f"/api/expedientes/{uid}/acceso", {"usuario": to.user.pk, "sobre": sealed})
    assert response.status_code == 200, response.content


def test_sharing_notifies_the_therapist_once(org: Organization, clinician: Any, patient: Any) -> None:
    """El terapeuta no tiene página de compartidos; se entera por la campana."""
    owner, colleague, supervisor = clinician(), clinician(), clinician(Role.SUPERVISOR)
    ana = patient("Ana")
    uid, record_key = _create(owner, org, [ana, patient("Beto")])
    _share(owner, colleague, uid, record_key)
    _share(owner, supervisor, uid, record_key)
    notices = colleague.http.get("/api/expedientes/avisos").json()
    assert len(notices) == 1
    notice = notices[0]
    assert notice["expediente"] == str(uid)
    assert notice["pacientes"] == ["Ana Prueba", "Beto Prueba"]
    assert notice["de"] == owner.user.full_name
    assert notice["paciente"] == ana.pk
    assert supervisor.http.get("/api/expedientes/avisos").json() == []  # sin capa A: sin aviso
    assert owner.http.get("/api/expedientes/avisos").json() == []
    assert AuditEvent.objects.filter(action="expedientes.avisos_listar").exists()


def test_seeing_a_notice_deletes_it_and_only_its_owner_can(
    org: Organization, clinician: Any, patient: Any
) -> None:
    owner, colleague = clinician(), clinician()
    uid, record_key = _create(owner, org, [patient()])
    _share(owner, colleague, uid, record_key)
    notice = colleague.http.get("/api/expedientes/avisos").json()[0]["uid"]
    assert owner.post(f"/api/expedientes/avisos/{notice}/visto").status_code == 404
    assert colleague.post(f"/api/expedientes/avisos/{notice}/visto").status_code == 200
    assert colleague.http.get("/api/expedientes/avisos").json() == []
    assert AuditEvent.objects.filter(action="expedientes.aviso_visto").exists()


def test_revoked_access_hides_the_notice(org: Organization, clinician: Any, patient: Any) -> None:
    owner, colleague = clinician(), clinician()
    uid, record_key = _create(owner, org, [patient()])
    _share(owner, colleague, uid, record_key)
    owner.http.delete(f"/api/expedientes/{uid}/acceso/{colleague.user.pk}")
    assert colleague.http.get("/api/expedientes/avisos").json() == []


def test_patients_shared_with_me_filter(org: Organization, clinician: Any, patient: Any) -> None:
    owner, colleague = clinician(), clinician()
    ana, beto, ceci = patient("Ana"), patient("Beto"), patient("Ceci")
    uid, record_key = _create(owner, org, [ana])
    _create(owner, org, [beto])  # no compartido
    _create(colleague, org, [ceci])  # propio del colega
    _share(owner, colleague, uid, record_key)
    listed = colleague.http.get("/api/pacientes?compartidos=true").json()
    assert [p["id"] for p in listed] == [ana.pk]
    assert owner.http.get("/api/pacientes?compartidos=true").json() == []
