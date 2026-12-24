"""spec/record-client-vectors.json: el archivo sigue abriendo con el cliente de Python y los
casos de check_note coinciden (el navegador corre lo mismo en vitest)."""

import json
import uuid

from apps.crypto import envelope as env
from apps.crypto.keys import b64d
from apps.records import client
from apps.records.client_vectors import PATH, build

V = json.loads(PATH.read_text())
KEY = bytes.fromhex(V["key"])
RECORD = uuid.UUID(V["record_uid"])


def test_envelopes_open_with_the_same_contexts() -> None:
    s = V["section"]
    assert client.decrypt_section(KEY, RECORD, s["section"], s["version"], s["sobre"]) == s["data"]
    n = V["note"]
    assert client.decrypt_note(KEY, RECORD, uuid.UUID(n["note_uid"]), n["rev"], n["sobre"]) == n["data"]
    a = V["addendum"]
    assert (
        client.decrypt_addendum(KEY, RECORD, uuid.UUID(a["note_uid"]), uuid.UUID(a["uid"]), a["sobre"])
        == a["text"]
    )
    t = V["task"]
    assert client.decrypt_task(KEY, RECORD, uuid.UUID(t["uid"]), t["rev"], t["sobre"]) == t["text"]
    at = V["attachment"]
    context = client.attachment_context(RECORD, uuid.UUID(at["uid"]), "contenido")
    assert env.decrypt(KEY, b64d(at["content"]), context) == b64d(at["content_plain"])
    for case in ("note_attachment", "addendum_attachment"):  # fase 9a: atados a su nota o anexo
        na = V[case]
        parent = client.note_parent(
            uuid.UUID(na["note_uid"]), uuid.UUID(na["addendum_uid"]) if na["addendum_uid"] else None
        )
        assert parent == na["parent"]
        context = client.attachment_context(RECORD, uuid.UUID(na["uid"]), "contenido", parent)
        assert env.decrypt(KEY, b64d(na["content"]), context) == b64d(at["content_plain"])
    r = V["result"]
    assert client.decrypt_result(KEY, RECORD, uuid.UUID(r["uid"]), r["sobre"]) == r["data"]
    rr = V["remote_result"]
    assert client.open_remote_result(KEY, RECORD, uuid.UUID(rr["uid"]), rr["sobre"]) == rr["data"]
    assert client.remote_keypair(KEY, uuid.UUID(rr["link_uid"]))[0] == b64d(rr["public"])
    c = V["consent"]  # fase 9b
    assert client.decrypt_consent(KEY, RECORD, uuid.UUID(c["uid"]), c["sobre"]) == c["data"]
    assert client.fill_consent(c["template"], c["values"]) == c["text"]
    rc = V["remote_consent"]  # fase 9c
    assert client.open_remote_consent(KEY, RECORD, uuid.UUID(rc["uid"]), rc["sobre"]) == rc["data"]
    assert rc["texto_sha256"] == c["sha256"]


def test_check_note_cases_match_the_generator() -> None:
    fresh = build()["check_note"]
    assert fresh == V["check_note"]
