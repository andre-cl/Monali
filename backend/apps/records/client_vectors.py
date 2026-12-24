"""Genera spec/record-client-vectors.json: `uv run python -m apps.records.client_vectors`.

Sobres hechos por el cliente de Python (apps/records/client.py) que el cliente del navegador
(frontend/src/records/client.ts) debe abrir con los mismos contextos, y casos de check_note
que ambos deben resolver igual. Los sobres llevan nonce al azar: se comparan abriéndolos.
"""

import hashlib
import json
import uuid
from pathlib import Path
from typing import Any

from apps.crypto import envelope as env
from apps.crypto.keys import b64e, record_key_id
from apps.records import client

PATH = Path(__file__).resolve().parents[3] / "spec" / "record-client-vectors.json"

KEY = bytes(range(32, 64))
RECORD = uuid.UUID(int=10)
NOTE = uuid.UUID(int=20)
ADDENDUM = uuid.UUID(int=30)
TASK = uuid.UUID(int=40)
ATTACHMENT = uuid.UUID(int=50)
RESULT = uuid.UUID(int=60)
LINK = uuid.UUID(int=70)
CONSENT = uuid.UUID(int=80)
CONSENT_TEMPLATE = "Yo, **{{paciente}}**, acepto con {{ profesionista }} ({{cedula}})."
CONSENT_VALUES = {"paciente": "Ana Prueba", "profesionista": "Dra. Ejemplo"}

DEFINITION: dict[str, Any] = {
    "clave": "t",
    "nombre": "T",
    "campos": [
        {"id": "motivo", "tipo": "texto_enriquecido", "etiqueta": "Motivo", "obligatorio": True},
        {"id": "riesgo", "tipo": "si_no", "etiqueta": "Riesgo", "alerta": {"igual": True}},
        {
            "id": "animo",
            "tipo": "escala",
            "etiqueta": "Ánimo",
            "min": 0,
            "max": 10,
            "alerta": {"a_lo_mas": 2},
        },
        {"id": "horas", "tipo": "numero", "etiqueta": "Horas", "alerta": {"al_menos": 12}},
        {"id": "cuando", "tipo": "fecha", "etiqueta": "Cuándo"},
        {
            "id": "modalidad",
            "tipo": "seleccion",
            "etiqueta": "Modalidad",
            "opciones": [{"valor": "presencial", "etiqueta": "P"}, {"valor": "crisis", "etiqueta": "C"}],
            "alerta": {"igual": "crisis"},
        },
    ],
}

CASES: list[tuple[dict[str, Any], bool]] = [
    ({"motivo": "x"}, True),
    ({"motivo": "x", "riesgo": True, "animo": 2, "horas": 12.5, "modalidad": "crisis"}, True),
    ({"motivo": "x", "animo": None, "cuando": "2026-11-16"}, True),
    ({}, False),
    ({}, True),
    ({"motivo": "  "}, True),
    ({"motivo": "x", "otro": 1}, True),
    ({"motivo": "x", "animo": 11}, True),
    ({"motivo": "x", "animo": 2.5}, True),
    ({"motivo": "x", "animo": True}, True),
    ({"motivo": "x", "riesgo": "sí"}, True),
    ({"motivo": "x", "cuando": "16/11/2026"}, True),
    ({"motivo": "x", "modalidad": "telefono"}, True),
]


def _case(values: dict[str, Any], complete: bool) -> dict[str, Any]:
    try:
        return {
            "values": values,
            "complete": complete,
            "alerts": client.check_note(DEFINITION, values, complete=complete),
        }
    except ValueError as exc:  # el mensaje termina con el id del campo
        return {"values": values, "complete": complete, "error": str(exc).split()[-1]}


def _remote(key_id: str, data: dict[str, Any]) -> dict[str, Any]:
    public, _private = client.remote_keypair(KEY, LINK)
    remote_key_id = client.remote_key_id(key_id, LINK)
    return {
        "link_uid": str(LINK),
        "key_id": remote_key_id,
        "public": b64e(public),
        "uid": str(RESULT),
        "data": data,
        **client.seal_remote_result(public, remote_key_id, RECORD, RESULT, data),
    }


def _note_attachment(key_id: str, content: bytes, addendum: uuid.UUID | None) -> dict[str, Any]:
    parent = client.note_parent(NOTE, addendum)
    context = client.attachment_context(RECORD, ATTACHMENT, "contenido", parent)
    return {
        "uid": str(ATTACHMENT),
        "note_uid": str(NOTE),
        "addendum_uid": str(addendum) if addendum else None,
        "parent": parent,
        "content": b64e(env.encrypt(KEY, key_id, content, context)),
    }


def _consent(key_id: str) -> dict[str, Any]:
    text = client.fill_consent(CONSENT_TEMPLATE, CONSENT_VALUES)
    data = {"texto": text, "nombre": "Ana Prueba", "trazo": None}
    return {
        "uid": str(CONSENT),
        "template": CONSENT_TEMPLATE,
        "values": CONSENT_VALUES,
        "text": text,
        "sha256": hashlib.sha256(text.encode()).hexdigest(),
        "data": data,
        **client.encrypt_consent(KEY, key_id, RECORD, CONSENT, data),
    }


def _remote_consent(key_id: str) -> dict[str, Any]:
    public, _private = client.remote_keypair(KEY, LINK)
    remote_key_id = client.remote_key_id(key_id, LINK)
    data = {
        "texto": client.fill_consent(CONSENT_TEMPLATE, CONSENT_VALUES),
        "nombre": "Ana Prueba",
        "trazo": None,
    }
    return {
        "link_uid": str(LINK),
        "key_id": remote_key_id,
        "data": data,
        **client.seal_remote_consent(public, remote_key_id, RECORD, CONSENT, data),
    }


def build() -> dict[str, Any]:
    key_id = record_key_id(RECORD, 1)
    section = {"texto": "Historia **sintética**", "lista": [1, 2]}
    note = {"campos": {"motivo": "Durmió mejor", "riesgo": False}, "alertas": []}
    meta = {"nombre": "a.pdf", "tipo": "application/pdf"}
    content = b"%PDF-1.4 sintetico"
    result = {
        "respuestas": {"r1": 2, "r9": 1},
        "puntajes": {"total": {"puntaje": 3, "corte": 0}},
        "alertas": ["r9"],
    }
    return {
        "_comment": "Generado por backend/apps/records/client_vectors.py. No editar a mano.",
        "key": KEY.hex(),
        "key_id": key_id,
        "record_uid": str(RECORD),
        "section": {
            "section": "historia",
            "version": 3,
            "data": section,
            **client.encrypt_section(KEY, key_id, RECORD, "historia", 3, section),
        },
        "note": {
            "note_uid": str(NOTE),
            "rev": 2,
            "data": note,
            "sobre": b64e(
                env.encrypt(
                    KEY,
                    key_id,
                    json.dumps(note, ensure_ascii=False).encode(),
                    client.note_context(RECORD, NOTE, 2),
                )
            ),
        },
        "addendum": {
            "note_uid": str(NOTE),
            "uid": str(ADDENDUM),
            "text": "Aclaración",
            "sobre": b64e(
                env.encrypt(
                    KEY, key_id, "Aclaración".encode(), client.addendum_context(RECORD, NOTE, ADDENDUM)
                )
            ),
        },
        "task": {
            "uid": str(TASK),
            "rev": 1,
            **client.encrypt_task(KEY, key_id, RECORD, TASK, 1, "Registro de pensamientos"),
            "text": "Registro de pensamientos",
        },
        "attachment": {
            "uid": str(ATTACHMENT),
            "meta_data": meta,
            "meta": b64e(
                env.encrypt(
                    KEY,
                    key_id,
                    json.dumps(meta).encode(),
                    client.attachment_context(RECORD, ATTACHMENT, "meta"),
                )
            ),
            "content_plain": b64e(content),
            "content": b64e(
                env.encrypt(KEY, key_id, content, client.attachment_context(RECORD, ATTACHMENT, "contenido"))
            ),
        },
        "note_attachment": _note_attachment(key_id, content, None),
        "addendum_attachment": _note_attachment(key_id, content, ADDENDUM),
        "result": {
            "uid": str(RESULT),
            "data": result,
            **client.encrypt_result(KEY, key_id, RECORD, RESULT, result, template_id=1, template_version=1),
        },
        "remote_result": _remote(key_id, result),
        "consent": _consent(key_id),
        "remote_consent": _remote_consent(key_id),
        "check_note": {"definition": DEFINITION, "cases": [_case(v, c) for v, c in CASES]},
    }


if __name__ == "__main__":
    PATH.write_text(json.dumps(build(), ensure_ascii=False, indent=2) + "\n")
    print(f"Escrito {PATH}")
