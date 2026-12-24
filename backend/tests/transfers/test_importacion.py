"""Importar el paquete Monali (fase 12c): los sobres llegan byte a byte a una org vacía.

El "navegador" de estas pruebas hace lo que hace frontend/src/export/importar.ts: abre las llaves de
expediente con las entregas de quien exportó y las vuelve a envolver para quien importa.
"""

# ruff: noqa: F811  (los fixtures importados se reciben como argumentos)

import hashlib
import uuid
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from django.test import Client, override_settings

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.crypto import envelope as env
from apps.crypto import keys, services, signing
from apps.crypto.keys import b64d, b64e
from apps.crypto.models import ImportedSigner
from apps.finance.models import Expense
from apps.orgs.models import Location, Membership, Organization, Role, Room
from apps.patients.models import Patient
from apps.records import client
from apps.records.models import Note
from apps.scheduling.models import Appointment, AppointmentType, Payment
from apps.scheduling.services import book
from apps.templates_engine.models import Template
from tests.conftest import PASSWORD, post
from tests.records.conftest import Clinician, clinician, org, patient  # noqa: F401 (fixtures)
from tests.records.test_api import _create, _write
from tests.records.test_consents import _sign_in_session
from tests.records.test_note_attachments import _addendum, _upload
from tests.records.test_notes import SOAP_OK, _key_id, _save, _sign
from tests.scheduling.conftest import local, open_all_week
from tests.transfers.test_exportacion import _start

pytestmark = pytest.mark.django_db

EXPORT = "/api/exportaciones"
URL = "/api/importaciones"
PROPIA = """clave: seguimiento_breve
nombre: {es: Seguimiento breve, en: Brief follow-up}
campos:
  - id: resumen
    tipo: texto_corto
    etiqueta: {es: Resumen, en: Summary}
    obligatorio: true
"""

VACIA: dict[str, Any] = {
    "pacientes": [],
    "tipos": [],
    "citas": [],
    "pagos": [],
    "gastos": [],
    "salas": [],
    "personas": [],
    "plantillas": [],
    "yo": 0,
}


@pytest.fixture(autouse=True)
def _volume(tmp_path: Path) -> Any:
    with override_settings(ADJUNTOS_DIR=str(tmp_path)):
        yield tmp_path


def _persona(org: Organization, make_member: Callable[..., User], role: str = Role.ADMIN) -> Clinician:
    """Como el fixture `clinician`, para otra organización."""
    user = make_member(org, role)
    bundle, _secrets = keys.build_user_bundle(PASSWORD, ops=1, mem=8192)
    services.register_user_keys(user, bundle)
    services.grant_org_key(org, user)
    master = keys.derive_master(PASSWORD, keys.b64d(bundle["kdf"]["salt"]), 1, 8192)
    private = env.decrypt(
        keys.subkey(master, keys.WRAP), keys.b64d(bundle["privada"]), keys.PRIVATE_KEY_CONTEXT
    )
    http = Client()
    http.force_login(user)
    return Clinician(user, http, keys.b64d(bundle["publica"]), private)


def _origen(org: Organization, clinician: Any, patient: Any) -> Clinician:
    """Org A con un poco de todo: historial, llave rotada, nota firmada con adjunto y anexo, borrador,
    plantilla propia, prueba, consentimiento, tarea, citas, pagos y gastos."""
    yo: Clinician = clinician()
    ana, beto = patient("Ana"), patient("Beto")
    uid, key = _create(yo, org, [ana, beto])
    _write(yo, uid, key, "historia", 1, {"motivo": "uno"})
    _write(yo, uid, key, "historia", 2, {"motivo": "dos"})
    nota = uuid.uuid4()
    _save(yo, uid, key, nota, 1, {"subjetivo": "borrador"})
    _save(yo, uid, key, nota, 2, SOAP_OK, complete=True)
    assert _upload(yo, uid, key, nota).status_code == 200
    assert _sign(yo, uid, nota, 2).status_code == 200
    _upload(yo, uid, key, nota, _addendum(yo, uid, key, nota))
    _upload(yo, uid, key)  # suelto
    assert _sign_in_session(yo, uid, key).status_code == 200
    phq9 = Template.objects.get(organization__isnull=True, key="phq9")
    resultado = uuid.uuid4()
    body = client.encrypt_result(
        key, _key_id(uid), uid, resultado, {"alertas": []}, template_id=phq9.pk, template_version=1
    )
    assert yo.post(f"/api/expedientes/{uid}/pruebas/{resultado}", body).status_code == 200
    tarea = uuid.uuid4()
    body = client.encrypt_task(key, _key_id(uid), uid, tarea, 1, "Registro de pensamientos")
    assert (
        yo.post(f"/api/expedientes/{uid}/tareas/{tarea}", {**body, "paciente": ana.pk}, "put").status_code
        == 200
    )

    # Llave v2: lo nuevo se cifra con ella; lo viejo sigue con la v1.
    nueva = keys.random_key()
    org_key, org_key_id = yo.org_key()
    body = client.new_record(
        nueva, {yo.user.pk: yo.public}, org_key=org_key, org_key_id=org_key_id, record_uid=uid, version=2
    )
    assert yo.post(f"/api/expedientes/{uid}/llave", body).status_code == 200
    _write(yo, uid, nueva, "historia", 3, {"motivo": "tres"})
    propia = yo.post("/api/plantillas", {"fuente": PROPIA})
    assert propia.status_code == 200, propia.content
    borrador = uuid.uuid4()
    sobre = client.encrypt_note(
        nueva,
        _key_id(uid),
        uid,
        borrador,
        1,
        propia.json()["definicion"],
        {"resumen": "va bien"},
        template_id=propia.json()["id"],
        template_version=1,
        complete=False,
    )
    assert yo.post(f"/api/expedientes/{uid}/notas/{borrador}", sobre, "put").status_code == 200

    location = Location.unscoped.create(organization=org, name="Centro", address="Calle 1")
    sala = Room.unscoped.create(organization=org, location=location, name="Sala 1")
    tipo = AppointmentType.unscoped.create(
        organization=org, name="Sesión", duration_minutes=50, price=Decimal("800"), color="#3366AA"
    )
    open_all_week(org, yo.user)
    cita = book(
        org, therapist=yo.user, patient=ana, type=tipo, room=sala, start=local(0, 10), created_by=yo.user
    )
    Appointment.unscoped.filter(pk=cita.pk).update(status="completada", price=Decimal("750"))
    Payment.unscoped.create(
        organization=org,
        appointment=cita,
        number=7,
        amount=Decimal("500"),
        kind="pago",
        method="efectivo",
        paid_at=local(0, 11),
        created_by=yo.user,
        voided_at=local(0, 12),
        voided_by=yo.user,
    )
    Expense.unscoped.create(
        organization=org,
        concept="Renta",
        category="renta",
        amount=Decimal("6500"),
        date=local(0, 9).date(),
        therapist=yo.user,
        room=sala,
        monthly=True,
        created_by=yo.user,
    )
    return yo


def _exportar(yo: Clinician) -> dict[str, Any]:
    """Lo que junta frontend/src/export/exportar.ts `reunir`, con las llaves ya abiertas."""
    uid = _start(yo.http)
    capa = yo.http.get(f"{EXPORT}/{uid}/capa-a").json()
    exps, despues = [], 0
    while despues is not None:
        page = yo.http.get(f"{EXPORT}/{uid}/expedientes", {"despues": despues}).json()
        exps += page["expedientes"]
        despues = page["siguiente"]
    for exp in exps:
        exp["llaves_abiertas"] = {
            k["key_id"]: env.open_sealed(yo.public, yo.private, b64d(k["sobre"])) for k in exp["llaves"]
        }
        exp["archivos"] = {
            a["uid"]: b"".join(
                yo.http.get(f"/api/expedientes/{exp['uid']}/adjuntos/{a['uid']}").streaming_content
            )
            for a in exp["adjuntos"]
        }
    return {"capa_a": capa, "expedientes": exps}


def _vaciar(org: Organization) -> None:
    """Los uid son únicos en toda la base y en una instancia nueva no existen: se borra la org A como
    lo hace la supresión ARCO (los pacientes se llevan citas y expedientes)."""
    Payment.unscoped.filter(organization=org).delete()
    Expense.unscoped.filter(organization=org).delete()
    Patient.unscoped.filter(organization=org).delete()


def _llaves(yo: Clinician, exp: dict[str, Any]) -> list[dict[str, Any]]:
    """Cada versión de la llave, envuelta de nuevo para quien importa (mismo key_id)."""
    org_key, org_key_id = yo.org_key()
    out = []
    for key_id, key in sorted(exp["llaves_abiertas"].items(), key=lambda kv: int(kv[0].rsplit(":", 1)[1])):
        version = int(key_id.rsplit(":", 1)[1])
        body = client.new_record(
            key,
            {yo.user.pk: yo.public},
            org_key=org_key,
            org_key_id=org_key_id,
            record_uid=uuid.UUID(exp["uid"]),
            version=version,
            signer_private=yo.private,
        )
        out.append({"version": version, **{k: body[k] for k in ("copia_org", "entregas", "firmas")}})
    return out


def _importar(yo: Clinician, paquete: dict[str, Any], *, cambiar: Callable[..., None] | None = None) -> Any:
    capa = paquete["capa_a"]
    conteos = {k: len(capa[k]) for k in ("pacientes", "citas", "pagos", "gastos")}
    conteos["expedientes"] = len(paquete["expedientes"])
    start = post(yo.http, URL, {"capa_a": capa, "conteos": conteos})
    if start.status_code != 200:
        return start
    uid = start.json()["uid"]
    for exp in paquete["expedientes"]:
        for adj, datos in exp["archivos"].items():
            r = yo.http.put(
                f"{URL}/{uid}/adjuntos/{exp['uid']}/{adj}", datos, content_type="application/octet-stream"
            )
            assert r.status_code == 200, r.content
        envio = {k: v for k, v in exp.items() if k not in ("llaves", "llaves_abiertas", "archivos")}
        envio["llaves"] = _llaves(yo, exp)
        if cambiar:
            cambiar(envio)
        r = post(yo.http, f"{URL}/{uid}/expedientes", {"expedientes": [envio]})
        if r.status_code != 200:
            return r
    return post(yo.http, f"{URL}/{uid}/terminar")


def h(sobre: str) -> str:
    return hashlib.sha256(b64d(sobre)).hexdigest()


def _sobres(paquete: dict[str, Any]) -> list[str]:
    """Hash de cada sobre y de cada archivo: lo que la puerta de salida pide que no cambie."""
    out: list[str] = []
    for exp in paquete["expedientes"]:
        out += [h(x["sobre"]) for x in exp["historial"]]
        for n in exp["notas"]:
            out += [h(n["sobre"]), n["firma_autor"] or "", n["sha256"] or "", str(n["rev"])]
            out += [h(a["sobre"]) for a in n["anexos"]]
        out += [h(a["meta"]) + (a["firma"] or "") for a in exp["adjuntos"]]
        out += [hashlib.sha256(d).hexdigest() for d in exp["archivos"].values()]
        out += [h(x["sobre"]) for x in exp["pruebas"] + exp["consentimientos"] + exp["tareas"]]
        out += [exp["uid"], *sorted(exp["llaves_abiertas"])]
    return sorted(out)


def _capa(capa: dict[str, Any]) -> dict[str, Any]:
    """La capa A sin los ids de la base (cambian de instancia a instancia)."""
    nombres = {p["id"]: p["nombres"] for p in capa["pacientes"]}
    tipos = {t["id"]: t["nombre"] for t in capa["tipos"]}
    salas = {s["id"]: s["nombre"] for s in capa["salas"]}
    quitar = ("id", "alta", "ultima_atencion")
    return {
        "pacientes": sorted(
            [{k: v for k, v in p.items() if k not in quitar} for p in capa["pacientes"]], key=str
        ),
        "tipos": sorted([{k: v for k, v in t.items() if k != "id"} for t in capa["tipos"]], key=str),
        "salas": sorted((s["nombre"], s["consultorio"], s["direccion"]) for s in capa["salas"]),
        "citas": sorted(
            (
                c["uid"],
                c["inicio"],
                c["fin"],
                c["estado"],
                c["precio"],
                nombres[c["paciente"]],
                tipos[c["tipo"]],
                salas.get(c["sala"]),
            )
            for c in capa["citas"]
        ),
        "pagos": sorted(
            (
                p["uid"],
                p["numero"],
                p["monto"],
                p["tipo"],
                p["metodo"],
                p["pagado"],
                p["anulado_el"],
                p["cita"],
            )
            for p in capa["pagos"]
        ),
        "gastos": sorted(
            (g["uid"], g["concepto"], g["monto"], g["fecha"], g["mensual"], g["hasta"], salas.get(g["sala"]))
            for g in capa["gastos"]
        ),
    }


def test_exportar_e_importar_deja_todo_identico(
    org: Organization,
    clinician: Any,
    patient: Any,
    make_org: Callable[..., Organization],
    make_member: Callable[..., User],
) -> None:
    antes = _exportar(_origen(org, clinician, patient))
    _vaciar(org)
    nueva = make_org(mode=Organization.Mode.MULTI)
    yo = _persona(nueva, make_member)

    r = _importar(yo, antes)
    assert r.status_code == 200, r.content
    despues = _exportar(yo)

    assert _sobres(despues) == _sobres(antes)
    assert _capa(despues["capa_a"]) == _capa(antes["capa_a"])
    # Las firmas siguen valiendo con la pública del autor original (usuario histórico).
    [exp] = despues["expedientes"]
    firmada = next(n for n in exp["notas"] if n["firmada"])
    original = next(n for n in antes["expedientes"][0]["notas"] if n["firmada"])
    assert firmada["autor_firma_publica"] == original["autor_firma_publica"]
    adjuntos = [(a["uid"], b64d(a["firma"]) if a["firma"] else None) for a in firmada["adjuntos"]]
    message = signing.note_message_v2(
        uuid.UUID(exp["uid"]),
        uuid.UUID(firmada["uid"]),
        firmada["rev"],
        b64d(firmada["sobre"]),
        [(uuid.UUID(u), s) for u, s in adjuntos],
    )
    assert signing.verify(b64d(firmada["autor_firma_publica"]), message, b64d(firmada["firma_autor"]))
    historico = User.objects.get(pk=firmada["autor"])
    assert not historico.is_active and historico.full_name == original["autor_nombre"]
    assert str(ImportedSigner.objects.get(user=historico)).startswith("firmante importado")
    # No cuenta como miembro: no recibe llaves ni entra en rotaciones.
    assert not Membership.unscoped.filter(user=historico).exists()
    # El borrador era de quien exportó: ahora es de quien importa, que lo sigue editando.
    borrador = next(n for n in exp["notas"] if not n["firmada"])
    assert borrador["autor"] == yo.user.pk
    assert Template.objects.filter(organization=nueva, key="seguimiento_breve").exists()
    acciones = set(AuditEvent.objects.values_list("action", flat=True))
    assert {"importacion.empezar", "importacion.expedientes", "importacion.terminar"} <= acciones


def test_solo_en_una_org_vacia(
    org: Organization, clinician: Any, patient: Any, make_member: Callable[..., User]
) -> None:
    paquete = _exportar(_origen(org, clinician, patient))
    admin = _persona(org, make_member)  # la misma org: ya tiene pacientes
    r = _importar(admin, paquete)
    assert (r.status_code, r.json()["code"]) == (409, "no_vacia")


def test_solo_un_admin_importa(
    make_org: Callable[..., Organization], make_member: Callable[..., User]
) -> None:
    nueva = make_org(mode=Organization.Mode.MULTI)
    terapeuta = _persona(nueva, make_member, Role.TERAPEUTA)
    r = post(terapeuta.http, URL, {"capa_a": VACIA, "conteos": {}})
    assert r.status_code == 403


@pytest.mark.parametrize("dano", ["sobre", "firma", "llave_ajena"])
def test_un_paquete_alterado_se_rechaza(
    dano: str,
    org: Organization,
    clinician: Any,
    patient: Any,
    make_org: Callable[..., Organization],
    make_member: Callable[..., User],
) -> None:
    paquete = _exportar(_origen(org, clinician, patient))
    _vaciar(org)
    yo = _persona(make_org(mode=Organization.Mode.MULTI), make_member)

    def cambiar(exp: dict[str, Any]) -> None:
        firmada = next(n for n in exp["notas"] if n["firmada"])
        if dano == "sobre":
            crudo = bytearray(b64d(firmada["sobre"]))
            crudo[-1] ^= 1
            firmada["sobre"] = b64e(bytes(crudo))
        elif dano == "firma":
            firmada["firma_autor"] = b64e(b"\x00" * 64)
        else:
            otro = client.encrypt_section(keys.random_key(), "rec:otro:1", uuid.uuid4(), "historia", 1, {})
            exp["historial"][0]["sobre"] = otro["sobre"]

    r = _importar(yo, paquete, cambiar=cambiar)
    assert (r.status_code, r.json()["code"]) == (422, "alterado"), r.content
    assert not Note.unscoped.filter(organization__in=Organization.objects.exclude(pk=org.pk)).exists()


def test_adjunto_demasiado_grande(
    make_org: Callable[..., Organization], make_member: Callable[..., User]
) -> None:
    yo = _persona(make_org(mode=Organization.Mode.MULTI), make_member)
    uid = post(yo.http, URL, {"capa_a": VACIA, "conteos": {}}).json()["uid"]
    with override_settings(ADJUNTO_MAX_MB=0):
        r = yo.http.put(
            f"{URL}/{uid}/adjuntos/{uuid.uuid4()}/{uuid.uuid4()}",
            b"x" * 1024,
            content_type="application/octet-stream",
        )
    assert r.status_code == 413


def test_los_conteos_tienen_que_cuadrar(
    org: Organization,
    clinician: Any,
    patient: Any,
    make_org: Callable[..., Organization],
    make_member: Callable[..., User],
) -> None:
    paquete = _exportar(_origen(org, clinician, patient))
    _vaciar(org)
    yo = _persona(make_org(mode=Organization.Mode.MULTI), make_member)
    capa = paquete["capa_a"]
    conteos = {k: len(capa[k]) for k in ("pacientes", "citas", "pagos", "gastos")} | {"expedientes": 1}
    uid = post(yo.http, URL, {"capa_a": capa, "conteos": conteos}).json()["uid"]
    r = post(yo.http, f"{URL}/{uid}/terminar")
    assert (r.status_code, r.json()["code"]) == (422, "conteos")
