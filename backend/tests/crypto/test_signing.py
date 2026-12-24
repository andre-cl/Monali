"""Firmas Ed25519 (fase 6c): llave de firma derivada de la privada X25519, entregas y notas."""

import uuid

import pytest

from apps.crypto import keys, signing

pytestmark = pytest.mark.django_db


def test_signing_key_comes_from_the_private_key() -> None:
    public, private = keys.new_keypair()
    first, again = signing.sign_public(private), signing.sign_public(private)
    assert first == again and len(first) == 32  # quien abre su privada tiene su llave de firma
    _other_public, other_private = keys.new_keypair()
    assert signing.sign_public(other_private) != first
    assert public != first  # no es la misma llave que la de cifrado


def test_sign_and_verify() -> None:
    _public, private = keys.new_keypair()
    message = b"monali"
    signature = signing.sign(private, message)
    assert len(signature) == 64
    assert signing.verify(signing.sign_public(private), message, signature)
    assert not signing.verify(signing.sign_public(private), b"otra cosa", signature)
    assert not signing.verify(signing.sign_public(private), message, b"\x00" * 64)
    assert not signing.verify(b"corta", message, signature)


def test_possession_proof() -> None:
    _public, private = keys.new_keypair()
    sign_public = signing.sign_public(private)
    proof = signing.sign(private, signing.possession_message(sign_public))
    assert signing.verify(sign_public, signing.possession_message(sign_public), proof)


def test_messages_bind_every_field() -> None:
    env = b"sobre"
    base = signing.grant_message("org:1:1", 5, env)
    assert base != signing.grant_message("org:1:2", 5, env)
    assert base != signing.grant_message("org:1:1", 6, env)
    assert base != signing.grant_message("org:1:1", 5, b"otro")
    record, note = uuid.uuid4(), uuid.uuid4()
    note_message = signing.note_message(record, note, 2, env)
    assert note_message != signing.note_message(record, note, 3, env)
    assert note_message != signing.note_message(uuid.uuid4(), note, 2, env)


def test_attachment_message_binds_owner_name_and_content() -> None:
    record, note, addendum, att = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    base = signing.attachment_message(record, note, None, att, b"meta", b"archivo")
    assert base != signing.attachment_message(record, None, None, att, b"meta", b"archivo")
    assert base != signing.attachment_message(record, note, addendum, att, b"meta", b"archivo")
    assert base != signing.attachment_message(record, note, None, uuid.uuid4(), b"meta", b"archivo")
    assert base != signing.attachment_message(record, note, None, att, b"otro", b"archivo")
    assert base != signing.attachment_message(record, note, None, att, b"meta", b"otro")


def test_note_v2_binds_its_attachment_signatures() -> None:
    """Quitar, agregar o cambiar un adjunto cambia el mensaje de la nota."""
    record, note, a, b = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    both = signing.note_message_v2(record, note, 2, b"sobre", [(a, b"firma-a"), (b, None)])
    assert both == signing.note_message_v2(record, note, 2, b"sobre", [(b, None), (a, b"firma-a")])
    assert both != signing.note_message_v2(record, note, 2, b"sobre", [(a, b"firma-a")])
    assert both != signing.note_message_v2(record, note, 2, b"sobre", [(a, b"otra"), (b, None)])
    empty = signing.note_message_v2(record, note, 2, b"sobre", [])
    assert empty != signing.note_message(record, note, 2, b"sobre")  # una firma v2 nunca vale como v1


def test_server_signature_uses_the_master_key(settings: pytest.FixtureRequest) -> None:
    signature = signing.server_sign(b"entrega")
    assert signing.verify(signing.server_sign_public(), b"entrega", signature)
    settings.MASTER_KEY = bytes(range(1, 33))  # type: ignore[attr-defined]
    assert not signing.verify(signing.server_sign_public(), b"entrega", signature)


def test_fingerprint_is_short_grouped_and_stable() -> None:
    _public, private = keys.new_keypair()
    fp = signing.fingerprint(signing.sign_public(private))
    assert fp == signing.fingerprint(signing.sign_public(private))
    groups = fp.split(" ")
    assert len(groups) == 8 and all(len(g) == 4 for g in groups)
