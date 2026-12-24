"""Lo que hace el CLIENTE con un expediente (en la fase 6, frontend/src/records).

El servidor nunca cifra ni descifra la capa clínica. Este módulo lo usan las
pruebas, monali_seed y quien quiera escribir un cliente en Python.
"""

import hashlib
import json
import re
import uuid
from datetime import UTC, datetime
from typing import Any

from apps.crypto import envelope as env
from apps.crypto import signing
from apps.crypto.keys import b64d, b64e, public_from_private, record_context, record_key_id, subkey
from apps.records import filetype


def section_context(record_uid: uuid.UUID, section: str, version: int) -> str:
    return f"record:{record_uid}:{section}:{version}"


def note_parent(note_uid: uuid.UUID, addendum_uid: uuid.UUID | None = None) -> str:
    """Padre de un adjunto de nota (o de uno de sus anexos), para su contexto (fase 9a)."""
    return f"nota:{note_uid}" + (f":anexo:{addendum_uid}" if addendum_uid else "")


def attachment_context(
    record_uid: uuid.UUID, attachment_uid: uuid.UUID, part: str, parent: str | None = None
) -> str:
    # Sin padre, el contexto de siempre: los adjuntos sueltos de antes siguen abriendo.
    prefix = f"{parent}:" if parent else ""
    return f"record:{record_uid}:{prefix}adjunto:{attachment_uid}:{part}"


def new_record(
    record_key: bytes,
    recipients: dict[int, bytes],
    *,
    org_key: bytes | None = None,
    org_key_id: str | None = None,
    record_uid: uuid.UUID | None = None,
    version: int = 1,
    signer_private: bytes | None = None,
) -> dict[str, Any]:
    """Cuerpo para POST /api/expedientes (o /llave con la versión siguiente).

    recipients: {id de usuario: llave pública}. org_key: solo si la política es "clinic".
    signer_private: la privada de quien entrega; firma cada entrega (obligatorio en E2E)."""
    record_uid = record_uid or uuid.uuid4()
    key_id = record_key_id(record_uid, version)
    copy = None
    if org_key is not None and org_key_id is not None:
        copy = b64e(env.encrypt(org_key, org_key_id, record_key, record_context(key_id)))
    sealed = {user_id: env.seal(public, key_id, record_key) for user_id, public in recipients.items()}
    firmas = {}
    if signer_private is not None:
        firmas = {
            str(user_id): b64e(signing.sign(signer_private, signing.grant_message(key_id, user_id, data)))
            for user_id, data in sealed.items()
        }
    return {
        "record_uid": str(record_uid),
        "copia_org": copy,
        "entregas": {str(user_id): b64e(data) for user_id, data in sealed.items()},
        "firmas": firmas,
    }


def encrypt_section(
    record_key: bytes, key_id: str, record_uid: uuid.UUID, section: str, version: int, data: dict[str, Any]
) -> dict[str, Any]:
    """Cuerpo para POST /api/expedientes/<uid>/secciones/<sección>."""
    plaintext = json.dumps(data, ensure_ascii=False).encode()
    sealed = env.encrypt(record_key, key_id, plaintext, section_context(record_uid, section, version))
    return {"version": version, "sobre": b64e(sealed)}


def decrypt_section(record_key: bytes, record_uid: uuid.UUID, section: str, version: int, sobre: str) -> Any:
    return json.loads(env.decrypt(record_key, b64d(sobre), section_context(record_uid, section, version)))


def consent(notice_version: str, signed_by: str) -> dict[str, str]:
    """Evidencia del consentimiento: versión del aviso de privacidad, fecha y firma escrita."""
    if not notice_version.strip() or not signed_by.strip():
        raise ValueError("Faltan la versión del aviso o la firma.")
    return {
        "aviso_version": notice_version,
        "fecha": datetime.now(UTC).isoformat(),
        "firma": signed_by.strip(),
    }


def check_diagnoses(diagnoses: list[dict[str, str]], known_codes: set[str]) -> list[dict[str, str]]:
    """Cada diagnóstico debe existir en el catálogo CIE (consultado en /api/catalogos/cie)."""
    unknown = [d["codigo"] for d in diagnoses if d["codigo"].upper() not in known_codes]
    if unknown:
        raise ValueError(f"Claves CIE que no existen en el catálogo: {', '.join(unknown)}")
    return diagnoses


def encrypt_attachment(
    record_key: bytes,
    key_id: str,
    record_uid: uuid.UUID,
    filename: str,
    content: bytes,
    *,
    parent: str | None = None,
    audio: bool = False,
) -> dict[str, Any]:
    """(Partes para POST /api/expedientes/<uid>/adjuntos). Revisa el tipo por contenido ANTES
    de cifrar: después, el servidor ya no puede verlo. `parent` = note_parent(...) si es de una nota.
    `audio`: el de la sesión (fase 13f), que solo admite audio."""
    mime = filetype.check(filename, content[: filetype.HEAD_BYTES], audio)
    attachment_uid = uuid.uuid4()
    meta = json.dumps({"nombre": filename, "tipo": mime}).encode()
    return {
        "uid": str(attachment_uid),
        "archivo": env.encrypt(
            record_key, key_id, content, attachment_context(record_uid, attachment_uid, "contenido", parent)
        ),
        "meta": b64e(
            env.encrypt(
                record_key, key_id, meta, attachment_context(record_uid, attachment_uid, "meta", parent)
            )
        ),
    }


# --- Notas, anexos y tareas (fase 4) ---


def sign_attachment(
    private_key: bytes,
    record_uid: uuid.UUID,
    parts: dict[str, Any],
    note_uid: uuid.UUID | None = None,
    addendum_uid: uuid.UUID | None = None,
) -> str:
    """Firma de quien sube, sobre las partes de encrypt_attachment."""
    message = signing.attachment_message(
        record_uid, note_uid, addendum_uid, uuid.UUID(parts["uid"]), b64d(parts["meta"]), parts["archivo"]
    )
    return b64e(signing.sign(private_key, message))


def note_context(record_uid: uuid.UUID, note_uid: uuid.UUID, rev: int) -> str:
    return f"record:{record_uid}:nota:{note_uid}:{rev}"


def addendum_context(record_uid: uuid.UUID, note_uid: uuid.UUID, addendum_uid: uuid.UUID) -> str:
    return f"record:{record_uid}:nota:{note_uid}:anexo:{addendum_uid}"


def task_context(record_uid: uuid.UUID, task_uid: uuid.UUID, rev: int) -> str:
    return f"record:{record_uid}:tarea:{task_uid}:{rev}"


def _empty(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _valid_value(field: dict[str, Any], value: Any) -> bool:
    kind = field["tipo"]
    if kind in ("texto_enriquecido", "texto_corto"):
        return isinstance(value, str)  # Markdown: se sanitiza al MOSTRAR (frontend/src/notes)
    if kind == "si_no":
        return isinstance(value, bool)
    if kind == "seleccion":
        return value in {o["valor"] for o in field["opciones"]}
    if kind == "escala":
        return isinstance(value, int) and _is_number(value) and field["min"] <= value <= field["max"]
    if kind == "numero":
        return _is_number(value)
    try:  # fecha
        datetime.strptime(value, "%Y-%m-%d")  # una fecha sin hora
    except (TypeError, ValueError):
        return False
    return True


def _alert(field: dict[str, Any], value: Any) -> bool:
    rule = field.get("alerta", {})
    if "igual" in rule:
        return bool(value == rule["igual"])
    return ("al_menos" in rule and value >= rule["al_menos"]) or (
        "a_lo_mas" in rule and value <= rule["a_lo_mas"]
    )


def check_note(definition: dict[str, Any], values: dict[str, Any], *, complete: bool) -> list[str]:
    """Valida los valores contra la versión de la plantilla y devuelve los ids con alerta.
    `complete=False` para el autoguardado de un borrador: pueden faltar obligatorios."""
    fields = {f["id"]: f for f in definition["campos"]}
    unknown = sorted(set(values) - set(fields))
    if unknown:
        raise ValueError(f"Campos que no están en la plantilla: {', '.join(unknown)}")
    alerts = []
    for field_id, field in fields.items():
        value = values.get(field_id)
        if _empty(value):
            if complete and field.get("obligatorio"):
                raise ValueError(f"Falta el campo obligatorio {field_id}")
            continue
        if not _valid_value(field, value):
            raise ValueError(f"Valor inválido en {field_id}")
        if "alerta" in field and _alert(field, value):
            alerts.append(field_id)
    return alerts


def encrypt_note(
    record_key: bytes,
    key_id: str,
    record_uid: uuid.UUID,
    note_uid: uuid.UUID,
    rev: int,
    definition: dict[str, Any],
    values: dict[str, Any],
    *,
    template_id: int,
    template_version: int,
    complete: bool,
) -> dict[str, Any]:
    """Cuerpo para PUT /api/expedientes/<uid>/notas/<nota>. Cuáles alertas se activaron va
    DENTRO del sobre; al servidor solo le llega `con_alerta` (sí/no) para el tablero."""
    alerts = check_note(definition, values, complete=complete)
    plaintext = json.dumps({"campos": values, "alertas": alerts}, ensure_ascii=False).encode()
    sealed = env.encrypt(record_key, key_id, plaintext, note_context(record_uid, note_uid, rev))
    return {
        "rev": rev,
        "sobre": b64e(sealed),
        "plantilla": template_id,
        "version_plantilla": template_version,
        "con_alerta": bool(alerts),
    }


def decrypt_note(record_key: bytes, record_uid: uuid.UUID, note_uid: uuid.UUID, rev: int, sobre: str) -> Any:
    return json.loads(env.decrypt(record_key, b64d(sobre), note_context(record_uid, note_uid, rev)))


def encrypt_addendum(
    record_key: bytes, key_id: str, record_uid: uuid.UUID, note_uid: uuid.UUID, text: str
) -> dict[str, Any]:
    """Cuerpo para POST /api/expedientes/<uid>/notas/<nota>/anexos (Markdown)."""
    addendum_uid = uuid.uuid4()
    context = addendum_context(record_uid, note_uid, addendum_uid)
    return {"uid": str(addendum_uid), "sobre": b64e(env.encrypt(record_key, key_id, text.encode(), context))}


def decrypt_addendum(
    record_key: bytes, record_uid: uuid.UUID, note_uid: uuid.UUID, addendum_uid: uuid.UUID, sobre: str
) -> str:
    context = addendum_context(record_uid, note_uid, addendum_uid)
    return env.decrypt(record_key, b64d(sobre), context).decode()


def encrypt_task(
    record_key: bytes, key_id: str, record_uid: uuid.UUID, task_uid: uuid.UUID, rev: int, description: str
) -> dict[str, Any]:
    """Parte cifrada de PUT /api/expedientes/<uid>/tareas/<tarea>; fecha, estado y envío van aparte."""
    context = task_context(record_uid, task_uid, rev)
    return {"rev": rev, "sobre": b64e(env.encrypt(record_key, key_id, description.encode(), context))}


def decrypt_task(record_key: bytes, record_uid: uuid.UUID, task_uid: uuid.UUID, rev: int, sobre: str) -> str:
    return env.decrypt(record_key, b64d(sobre), task_context(record_uid, task_uid, rev)).decode()


# --- Resultados de pruebas (fase 8b) ---


def result_context(record_uid: uuid.UUID, result_uid: uuid.UUID) -> str:
    return f"record:{record_uid}:prueba:{result_uid}"


def encrypt_result(
    record_key: bytes,
    key_id: str,
    record_uid: uuid.UUID,
    result_uid: uuid.UUID,
    data: dict[str, Any],
    *,
    template_id: int,
    template_version: int,
) -> dict[str, Any]:
    """Cuerpo para POST /api/expedientes/<uid>/pruebas/<resultado>. `data` es lo que calificó el
    navegador: {respuestas, puntajes, alertas}. Al servidor solo le llega `con_alerta`."""
    plaintext = json.dumps(data, ensure_ascii=False).encode()
    sealed = env.encrypt(record_key, key_id, plaintext, result_context(record_uid, result_uid))
    return {
        "sobre": b64e(sealed),
        "prueba": template_id,
        "version_prueba": template_version,
        "con_alerta": bool(data.get("alertas")),
    }


def decrypt_result(record_key: bytes, record_uid: uuid.UUID, result_uid: uuid.UUID, sobre: str) -> Any:
    return json.loads(env.decrypt(record_key, b64d(sobre), result_context(record_uid, result_uid)))


# --- Consentimientos (fase 9b) ---


def consent_context(record_uid: uuid.UUID, consent_uid: uuid.UUID) -> str:
    return f"record:{record_uid}:consentimiento:{consent_uid}"


def fill_consent(text: str, values: dict[str, str]) -> str:
    """El texto que ve el paciente: las variables {{x}} de la plantilla con su valor (o vacío)."""
    return re.sub(r"{{\s*(\w+)\s*}}", lambda m: values.get(m.group(1), ""), text)


def encrypt_consent(
    record_key: bytes, key_id: str, record_uid: uuid.UUID, consent_uid: uuid.UUID, data: dict[str, Any]
) -> dict[str, Any]:
    """Cuerpo (parcial) para POST /api/expedientes/<uid>/consentimientos/<uid del consentimiento>."""
    plaintext = json.dumps(data, ensure_ascii=False).encode()
    return {
        "sobre": b64e(env.encrypt(record_key, key_id, plaintext, consent_context(record_uid, consent_uid)))
    }


def decrypt_consent(record_key: bytes, record_uid: uuid.UUID, consent_uid: uuid.UUID, sobre: str) -> Any:
    return json.loads(env.decrypt(record_key, b64d(sobre), consent_context(record_uid, consent_uid)))


# --- Resultados remotos (fase 8c) ---
# El paciente no tiene la llave del expediente. Cada link tiene un par X25519 derivado de ella:
# privada = subkey(llave del expediente, etiqueta con el uid del link). El paciente sella a la
# pública; el terapeuta vuelve a derivar la privada. El contexto va DENTRO (la sealed box no
# admite AAD) y se compara al abrir.


def remote_key_id(record_key_id: str, link_uid: uuid.UUID) -> str:
    return f"{record_key_id}:remota:{link_uid.hex}"


def remote_keypair(record_key: bytes, link_uid: uuid.UUID) -> tuple[bytes, bytes]:
    """(pública, privada) X25519 del link."""
    private = subkey(record_key, f"monali:prueba-remota:v1:{link_uid.hex}")
    return public_from_private(private), private


def seal_remote_result(
    public_key: bytes, key_id: str, record_uid: uuid.UUID, result_uid: uuid.UUID, data: dict[str, Any]
) -> dict[str, Any]:
    """Cuerpo para POST /api/p/<token> (lo hace el navegador del paciente)."""
    content = {"contexto": result_context(record_uid, result_uid), **data}
    sealed = env.seal(public_key, key_id, json.dumps(content, ensure_ascii=False).encode())
    return {"uid": str(result_uid), "sobre": b64e(sealed), "con_alerta": bool(data.get("alertas"))}


def open_remote_result(record_key: bytes, record_uid: uuid.UUID, result_uid: uuid.UUID, sobre: str) -> Any:
    return _open_remote(record_key, result_context(record_uid, result_uid), sobre)


def _open_remote(record_key: bytes, context: str, sobre: str) -> Any:
    data = b64d(sobre)
    try:
        link_uid = uuid.UUID(hex=env.key_id(data).rpartition(":remota:")[2])
    except ValueError as exc:
        raise env.CryptoError("formato") from exc
    public, private = remote_keypair(record_key, link_uid)
    content = json.loads(env.open_sealed(public, private, data))
    if content.pop("contexto", None) != context:
        raise env.CryptoError("autenticacion")  # lo movieron a otro resultado o consentimiento
    return content


# --- Consentimiento por link (fase 9c): el mismo par por link, otro contexto. ---


def seal_remote_consent(
    public_key: bytes, key_id: str, record_uid: uuid.UUID, consent_uid: uuid.UUID, data: dict[str, Any]
) -> dict[str, Any]:
    """Cuerpo para POST /api/c/<token>: {texto, nombre, trazo} sellado y el SHA-256 del texto."""
    content = {"contexto": consent_context(record_uid, consent_uid), **data}
    sealed = env.seal(public_key, key_id, json.dumps(content, ensure_ascii=False).encode())
    digest = hashlib.sha256(data["texto"].encode()).hexdigest()
    return {"uid": str(consent_uid), "sobre": b64e(sealed), "texto_sha256": digest}


def open_remote_consent(record_key: bytes, record_uid: uuid.UUID, consent_uid: uuid.UUID, sobre: str) -> Any:
    return _open_remote(record_key, consent_context(record_uid, consent_uid), sobre)
