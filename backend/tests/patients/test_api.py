import random
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest
from django.test import Client
from django.utils import timezone

from apps.accounts.models import User
from apps.audit.models import AuditEvent
from apps.country_mx.synthetic import synthetic_curp
from apps.orgs.models import Organization, Role
from apps.patients.models import Patient
from apps.patients.services import get_data
from tests.conftest import database_contains, post

rng = random.Random(4)
CANARY = "CANARIO-7731"


@pytest.fixture
def org(make_org: Callable[..., Organization]) -> Organization:
    return make_org()


@pytest.fixture
def as_role(
    org: Organization, make_member: Callable[..., User], login_as: Callable[[User], Client]
) -> Callable[[str], Client]:
    return lambda role: login_as(make_member(org, role))


def _new(client: Client, **data: Any) -> Any:
    body = {"nombres": "Ana", "apellidos": "Pérez López", "telefono": "5512345678", **data}
    return post(client, "/api/pacientes", body)


def test_create_list_search_and_edit(as_role: Callable[[str], Client]) -> None:
    client = as_role(Role.RECEPCIONISTA)  # la recepción da de alta a los pacientes
    curp = synthetic_curp(rng)
    liga = "https://meet.ejemplo.mx/ana"
    created = _new(client, email="Ana@Ejemplo.MX", pais={"curp": curp.lower()}, liga=f" {liga} ").json()
    assert created["pais"] == {"curp": curp}
    assert created["liga"] == liga
    assert created["email"] == "ana@ejemplo.mx"
    _new(client, nombres="José", apellidos="Núñez")
    assert [p["nombres"] for p in client.get("/api/pacientes?q=jose nunez").json()] == ["José"]
    assert len(client.get(f"/api/pacientes?q={curp[:6]}").json()) == 1
    assert len(client.get("/api/pacientes").json()) == 2
    edited = post(client, f"/api/pacientes/{created['id']}", {"telefono": "5599999999"}, "patch").json()
    assert (edited["telefono"], edited["nombres"]) == ("5599999999", "Ana")
    assert client.get(f"/api/pacientes/{created['id']}").json()["telefono"] == "5599999999"


def test_list_pages_and_decrypts_only_what_it_returns(
    as_role: Callable[[str], Client], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Prueba de carga (14d): con 5,000 pacientes la lista descifraba y mandaba a todos."""
    client = as_role(Role.RECEPCIONISTA)
    ids = [
        _new(client, nombres=n, apellidos=a).json()["id"]
        for n, a in [
            ("Ana", "Pérez"),
            ("Beto", "Ruiz"),
            ("Ceci", "Pérez"),
            ("Dani", "Soto"),
            ("Eva", "Pérez"),
        ]
    ]
    decrypted: list[int] = []

    def spy(patient: Patient) -> dict[str, Any]:
        decrypted.append(patient.pk)
        return get_data(patient)

    monkeypatch.setattr("apps.patients.api.get_data", spy)
    first = client.get("/api/pacientes?limite=2").json()
    assert [p["id"] for p in first] == ids[:2]
    assert len(decrypted) == 2  # sin búsqueda, solo la página
    # Con búsqueda se descifra hasta llenar la página, no más.
    decrypted.clear()
    found = client.get("/api/pacientes?q=perez&limite=2").json()
    assert [p["nombres"] for p in found] == ["Ana", "Ceci"]
    assert decrypted == ids[:3]
    assert len(client.get("/api/pacientes").json()) == 5  # sin límite, todos (importar archivos)
    assert client.get("/api/pacientes?limite=0").status_code == 422
    assert client.get("/api/pacientes?limite=201").status_code == 422


def _nombres(client: Client, query: str) -> tuple[int, list[str]]:
    page = client.get(f"/api/pacientes/pagina?{query}").json()
    return page["total"], [p["nombres"] for p in page["pacientes"]]


def test_numbered_pages_sorted_by_column(
    as_role: Callable[[str], Client], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Lista con páginas numeradas, N por página y orden por nombre o fecha (fase 15)."""
    client = as_role(Role.RECEPCIONISTA)
    names = [("Beto", "Benítez"), ("Ana", "Álvarez"), ("Ceci", "Cruz"), ("Dani", "Díaz")]
    ids = [_new(client, nombres=n, apellidos=a).json()["id"] for n, a in names]
    seen = timezone.now()
    Patient.unscoped.filter(pk=ids[2]).update(last_attended_at=seen)
    Patient.unscoped.filter(pk=ids[3]).update(last_attended_at=seen - timedelta(days=1))
    # Por defecto, nombre A→Z sin importar acentos ('Álvarez' antes de 'Benítez').
    assert _nombres(client, "por_pagina=10") == (4, ["Ana", "Beto", "Ceci", "Dani"])
    assert _nombres(client, "orden=-nombre&por_pagina=10&pagina=1") == (4, ["Dani", "Ceci", "Beto", "Ana"])
    for _ in range(8):
        _new(client, nombres="Zoe", apellidos="Zapata", forzar=True)  # mismos datos a propósito
    assert _nombres(client, "por_pagina=10&pagina=2") == (12, ["Zoe", "Zoe"])
    assert _nombres(client, "por_pagina=10&pagina=9") == (12, [])
    # Por fecha ordena la base y solo se descifra la página; sin atención, al final.
    decrypted: list[int] = []

    def spy(patient: Patient) -> dict[str, Any]:
        decrypted.append(patient.pk)
        return get_data(patient)

    monkeypatch.setattr("apps.patients.api.get_data", spy)
    assert _nombres(client, "orden=-ultima&por_pagina=10")[1][:2] == ["Ceci", "Dani"]
    assert _nombres(client, "orden=ultima&por_pagina=10")[1][:2] == ["Dani", "Ceci"]
    assert len(decrypted) == 20
    assert _nombres(client, "orden=-alta&por_pagina=10&pagina=2")[1] == ["Ana", "Beto"]  # recientes primero
    # Con búsqueda, el total cuenta solo las coincidencias.
    assert _nombres(client, "q=zapata&por_pagina=10&pagina=1")[0] == 8
    assert client.get("/api/pacientes/pagina?por_pagina=101").status_code == 422
    assert client.get("/api/pacientes/pagina?pagina=0").status_code == 422
    assert client.get("/api/pacientes/pagina?orden=telefono").status_code == 422
    assert AuditEvent.objects.filter(action="pacientes.listar").exists()


@pytest.mark.parametrize(
    "data",
    [
        {"nombres": " "},
        {"apellidos": ""},
        {"pais": {"curp": "MALA"}},
        {"pais": {"rfc": "X"}},
        {"email": "no-es-correo"},
        {"liga": "http://meet.ejemplo.mx/ana"},  # solo https
    ],
)
def test_validation(as_role: Callable[[str], Client], data: dict[str, Any]) -> None:
    response = _new(as_role(Role.ADMIN), **data)
    assert (response.status_code, response.json()["code"]) == (400, "datos")


def test_canary_scan_detects_plaintext(org: Organization) -> None:
    """Control positivo: si el escáner no encontrara nada nunca, el canario no probaría nada."""
    Organization.objects.filter(pk=org.pk).update(name=f"Clínica {CANARY}")
    assert database_contains(CANARY) == ["orgs_organization.name"]


def test_identity_is_encrypted_and_audit_has_no_personal_data(as_role: Callable[[str], Client]) -> None:
    client = as_role(Role.ADMIN)
    patient = _new(client, nombres=CANARY, apellidos=CANARY, domicilio=CANARY, telefono="CANARIO-7731").json()
    client.get(f"/api/pacientes/{patient['id']}")
    client.get(f"/api/pacientes?q={CANARY}")
    post(client, f"/api/pacientes/{patient['id']}", {"domicilio": f"{CANARY} 2"}, "patch")
    post(client, f"/api/pacientes/{patient['id']}/bloquear", {"motivo": CANARY})
    assert database_contains(CANARY) == []  # ni en pacientes ni en la bitácora
    actions = set(AuditEvent.objects.values_list("action", flat=True))
    assert {
        "pacientes.alta",
        "pacientes.ver",
        "pacientes.listar",
        "pacientes.editar",
        "pacientes.bloqueo",
    } <= actions


def test_archive_instead_of_delete(as_role: Callable[[str], Client]) -> None:
    client = as_role(Role.TERAPEUTA)
    patient = _new(client).json()
    post(client, f"/api/pacientes/{patient['id']}/archivar")
    assert client.get("/api/pacientes").json() == []
    assert [p["id"] for p in client.get("/api/pacientes?archivados=true").json()] == [patient["id"]]
    edit = post(client, f"/api/pacientes/{patient['id']}", {"telefono": "1"}, "patch")
    assert (edit.status_code, edit.json()["code"]) == (409, "archivado")
    post(client, f"/api/pacientes/{patient['id']}/desarchivar")
    assert len(client.get("/api/pacientes").json()) == 1
    assert client.delete(f"/api/pacientes/{patient['id']}").status_code == 405  # no existe borrar


def test_blocked_patient_is_invisible_even_for_admin(
    as_role: Callable[[str], Client], org: Organization
) -> None:
    admin = as_role(Role.ADMIN)
    patient = _new(admin).json()
    url = f"/api/pacientes/{patient['id']}"
    assert post(admin, f"{url}/bloquear", {"motivo": "Solicitud ARCO folio 12"}).status_code == 200
    assert admin.get("/api/pacientes").json() == []
    assert admin.get("/api/pacientes?archivados=true").json() == []
    attempts = [
        admin.get(url),
        post(admin, url, {"telefono": "1"}, "patch"),
        post(admin, f"{url}/archivar"),
        post(admin, f"{url}/bloquear"),
    ]
    assert [r.status_code for r in attempts] == [404] * 4
    assert AuditEvent.objects.filter(action="pacientes.acceso_bloqueado").count() == 4
    assert Patient.with_blocked.model.unscoped.filter(pk=patient["id"]).exists()  # se conserva


def test_other_orgs_patients_are_not_found(
    as_role: Callable[[str], Client], make_org: Callable[..., Organization], make_member: Callable[..., User],
    login_as: Callable[[User], Client],
) -> None:  # fmt: skip
    patient = _new(as_role(Role.ADMIN)).json()
    outsider = login_as(make_member(make_org(), Role.ADMIN))
    assert outsider.get(f"/api/pacientes/{patient['id']}").status_code == 404
    assert outsider.get("/api/pacientes").json() == []


@pytest.mark.parametrize("role", [Role.SUPERVISOR, Role.AUDITOR])
def test_roles_without_patient_access(as_role: Callable[[str], Client], role: str) -> None:
    assert as_role(role).get("/api/pacientes").status_code == 403
    assert as_role(role).get("/api/pacientes/pagina").status_code == 403


def test_example_patient_is_synthetic_single_and_removable(as_role: Callable[[str], Client]) -> None:
    client = as_role(Role.TERAPEUTA)
    real = _new(client).json()
    first = post(client, "/api/pacientes/ejemplo").json()
    assert (first["ejemplo"], first["nombres"], first["apellidos"]) == (True, "Paciente", "de ejemplo")
    assert first["pais"]["curp"]  # campos del país válidos, pero falsos
    assert post(client, "/api/pacientes/ejemplo").json()["id"] == first["id"]  # uno solo
    assert real["ejemplo"] is False
    # El recorrido se puede relanzar con pacientes reales: lo encuentra sin que sea el primero.
    assert [p["id"] for p in client.get("/api/pacientes?ejemplo=true&limite=1").json()] == [first["id"]]
    assert post(client, "/api/pacientes/ejemplo", method="delete").status_code == 200
    assert list(Patient.unscoped.values_list("pk", flat=True)) == [real["id"]]
    actions = set(AuditEvent.objects.values_list("action", flat=True))
    assert {"pacientes.ejemplo_alta", "pacientes.ejemplo_baja"} <= actions


@pytest.mark.django_db
def test_example_patient_needs_a_session() -> None:
    assert post(Client(), "/api/pacientes/ejemplo").status_code in (401, 403)
    assert post(Client(), "/api/pacientes/ejemplo", method="delete").status_code in (401, 403)


def test_possible_duplicate_warns_and_can_be_forced(as_role: Callable[[str], Client]) -> None:
    client = as_role(Role.RECEPCIONISTA)
    first = _new(client, nombres="José", apellidos="Núñez", fecha_nacimiento="1990-05-01").json()
    # Mismo nombre sin acentos ni mayúsculas y sin fecha: no contradice, avisa.
    warned = _new(client, nombres=" jose", apellidos="NUNEZ ")
    assert (warned.status_code, warned.json()["code"]) == (409, "duplicado")
    assert warned.json()["coincidencias"] == [
        {
            "id": first["id"],
            "nombres": "José",
            "apellidos": "Núñez",
            "fecha_nacimiento": "1990-05-01",
            "archivado": None,
        }
    ]
    assert Patient.unscoped.count() == 1
    forced = _new(client, nombres="jose", apellidos="NUNEZ", forzar=True)
    assert forced.status_code == 200
    assert "forzar" not in forced.json()
    event = AuditEvent.objects.get(action="pacientes.posible_duplicado")
    assert "José" not in str(event.data) and "jose" not in str(event.data)


def test_homonym_with_other_birth_date_is_not_a_duplicate(as_role: Callable[[str], Client]) -> None:
    client = as_role(Role.TERAPEUTA)
    _new(client, fecha_nacimiento="1990-05-01")
    assert _new(client, fecha_nacimiento="1985-01-01").status_code == 200


def test_same_curp_with_other_name_is_a_duplicate(as_role: Callable[[str], Client]) -> None:
    client = as_role(Role.TERAPEUTA)
    curp = synthetic_curp(rng)
    _new(client, pais={"curp": curp})
    warned = _new(client, nombres="Luz", apellidos="Mar", pais={"curp": curp.lower()})
    assert (warned.status_code, warned.json()["code"]) == (409, "duplicado")


def test_archived_match_warns_but_blocked_does_not(as_role: Callable[[str], Client]) -> None:
    admin = as_role(Role.ADMIN)
    archived = _new(admin).json()
    post(admin, f"/api/pacientes/{archived['id']}/archivar")
    warned = _new(admin).json()
    assert [m["id"] for m in warned["coincidencias"]] == [archived["id"]]
    assert warned["coincidencias"][0]["archivado"]
    blocked = _new(admin, nombres="Eva", apellidos="Soto").json()
    post(admin, f"/api/pacientes/{blocked['id']}/bloquear")
    assert _new(admin, nombres="Eva", apellidos="Soto").status_code == 200  # no revela al bloqueado


def test_el_paciente_elige_por_donde_le_llegan_los_avisos(as_role: Callable[[str], Client]) -> None:
    client = as_role(Role.RECEPCIONISTA)
    created = _new(client).json()
    url = f"/api/pacientes/{created['id']}"
    assert post(client, url, {"avisos_off": ["email"]}, "patch").json()["avisos_off"] == ["email"]
    assert client.get(url).json()["avisos_off"] == ["email"]
    assert post(client, url, {"avisos_off": ["sms"]}, "patch").status_code == 422
