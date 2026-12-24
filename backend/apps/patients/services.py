import json
import unicodedata
from datetime import datetime
from typing import Any

from django.db.models import Q

from apps.core_country import get_country_pack
from apps.crypto.master import decrypt_server, encrypt_server
from apps.orgs.models import Organization
from apps.patients.models import Patient


def _context(patient: Patient) -> str:
    return f"patient:{patient.uid}"


def set_data(patient: Patient, data: dict[str, Any]) -> None:
    patient.data_env = encrypt_server(json.dumps(data, ensure_ascii=False).encode(), _context(patient))


def get_data(patient: Patient) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(decrypt_server(bytes(patient.data_env), _context(patient)))
    return data


def full_name(patient: Patient) -> str:
    data = get_data(patient)
    return f"{data.get('nombres', '')} {data.get('apellidos', '')}".strip()


def set_block_reason(patient: Patient, reason: str) -> None:
    patient.block_reason_env = encrypt_server(reason.encode(), f"{_context(patient)}:bloqueo")


def fold(text: str) -> str:
    """Para buscar sin importar mayúsculas ni acentos: 'José' == 'jose'."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def matches(data: dict[str, Any], query: str) -> bool:
    needle = fold(query.strip())
    haystack = [
        data.get("nombres", ""),
        data.get("apellidos", ""),
        data.get("telefono", ""),
        data.get("email", ""),
    ]
    haystack += list(data.get("pais", {}).values())
    full_name = f"{data.get('nombres', '')} {data.get('apellidos', '')}"
    return any(needle in fold(str(value)) for value in [*haystack, full_name])


def possible_duplicates(data: dict[str, Any]) -> list[tuple[Patient, dict[str, Any]]]:
    """Quien podría ser la misma persona: mismo campo de país (CURP), o mismo nombre plegado sin
    fechas de nacimiento que se contradigan. Incluye archivados; los bloqueados no se ven."""

    def key(d: dict[str, Any]) -> tuple[str, str]:  # sin acentos, mayúsculas ni espacios de más
        return fold(" ".join(d["nombres"].split())), fold(" ".join(d["apellidos"].split()))

    name = key(data)
    born = data.get("fecha_nacimiento") or ""
    pais = set(data.get("pais", {}).items())
    found = []
    # shortcut: descifra a todos, como la búsqueda de list_patients; con >20k, índice ciego HMAC.
    for patient in Patient.objects.order_by("id").iterator(chunk_size=500):
        other = get_data(patient)
        other_born = other.get("fecha_nacimiento") or ""
        same_name = name == key(other)
        if pais & set(other.get("pais", {}).items()) or (
            same_name and (not born or not other_born or born == other_born)
        ):
            found.append((patient, other))
    return found


def mark_attended(patient_ids: Any, when: datetime) -> None:
    """Una atención (nota firmada o cita completada): la conservación NOM-004 corre desde la más reciente."""
    Patient.unscoped.filter(pk__in=patient_ids).filter(
        Q(last_attended_at__isnull=True) | Q(last_attended_at__lt=when)
    ).update(last_attended_at=when)


def retention_ends(patient: Patient, org: Organization) -> datetime:
    """Fin del plazo de conservación: años desde la última atención (o el alta, si nunca se atendió)."""
    years = org.retention_years or get_country_pack().retention_years
    start = patient.last_attended_at or patient.created_at
    try:
        return start.replace(year=start.year + years)
    except ValueError:  # 29 de febrero en un año que no es bisiesto
        return start.replace(year=start.year + years, day=28)
