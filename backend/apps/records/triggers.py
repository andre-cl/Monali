"""Triggers de notas firmadas y anexos: nadie los cambia, ni con SQL directo.

- Nota firmada: no hay UPDATE. Tampoco hay DELETE, salvo que su expediente ya esté marcado con
  `blocked_at`: así borra la supresión ARCO (`delete_or_hide_record` lo marca antes de borrar).
- Anexo: nunca hay UPDATE. Hay DELETE solo con la misma excepción ARCO.
- Un borrador sí se edita y se borra.
"""

_NOTE = "records_note"
_ADDENDUM = "records_noteaddendum"
_MESSAGE = "nota firmada o anexo: no se modifica"
_RECORD_BLOCKED = (
    "EXISTS (SELECT 1 FROM records_record r WHERE r.id = OLD.record_id AND r.blocked_at IS NOT NULL)"
)
_NOTE_RECORD_BLOCKED = (
    "EXISTS (SELECT 1 FROM records_note n JOIN records_record r ON r.id = n.record_id "
    "WHERE n.id = OLD.note_id AND r.blocked_at IS NOT NULL)"
)

_SQLITE_CREATE = [
    f"CREATE TRIGGER nota_firmada_no_update BEFORE UPDATE ON {_NOTE} WHEN OLD.signed_at IS NOT NULL "
    f"BEGIN SELECT RAISE(ABORT, '{_MESSAGE}'); END",
    f"CREATE TRIGGER nota_firmada_no_delete BEFORE DELETE ON {_NOTE} "
    f"WHEN OLD.signed_at IS NOT NULL AND NOT {_RECORD_BLOCKED} "
    f"BEGIN SELECT RAISE(ABORT, '{_MESSAGE}'); END",
    f"CREATE TRIGGER anexo_no_update BEFORE UPDATE ON {_ADDENDUM} "
    f"BEGIN SELECT RAISE(ABORT, '{_MESSAGE}'); END",
    f"CREATE TRIGGER anexo_no_delete BEFORE DELETE ON {_ADDENDUM} WHEN NOT {_NOTE_RECORD_BLOCKED} "
    f"BEGIN SELECT RAISE(ABORT, '{_MESSAGE}'); END",
]
_SQLITE_DROP = [
    "DROP TRIGGER nota_firmada_no_update",
    "DROP TRIGGER nota_firmada_no_delete",
    "DROP TRIGGER anexo_no_update",
    "DROP TRIGGER anexo_no_delete",
]

_PG_CREATE = [
    "CREATE FUNCTION nota_proteger() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
    f"IF OLD.signed_at IS NOT NULL AND (TG_OP = 'UPDATE' OR NOT {_RECORD_BLOCKED}) THEN "
    f"RAISE EXCEPTION '{_MESSAGE}'; END IF; "
    "IF TG_OP = 'DELETE' THEN RETURN OLD; END IF; RETURN NEW; END; $$",
    f"CREATE TRIGGER nota_proteger BEFORE UPDATE OR DELETE ON {_NOTE} "
    "FOR EACH ROW EXECUTE FUNCTION nota_proteger()",
    "CREATE FUNCTION anexo_proteger() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
    f"IF TG_OP = 'UPDATE' OR NOT {_NOTE_RECORD_BLOCKED} THEN RAISE EXCEPTION '{_MESSAGE}'; END IF; "
    "RETURN OLD; END; $$",
    f"CREATE TRIGGER anexo_proteger BEFORE UPDATE OR DELETE ON {_ADDENDUM} "
    "FOR EACH ROW EXECUTE FUNCTION anexo_proteger()",
    # TRUNCATE no dispara los triggers por fila.
    "CREATE FUNCTION nota_no_truncate() RETURNS trigger LANGUAGE plpgsql AS "
    f"$$ BEGIN RAISE EXCEPTION '{_MESSAGE}'; END; $$",
    f"CREATE TRIGGER nota_no_truncate BEFORE TRUNCATE ON {_NOTE} "
    "FOR EACH STATEMENT EXECUTE FUNCTION nota_no_truncate()",
    f"CREATE TRIGGER anexo_no_truncate BEFORE TRUNCATE ON {_ADDENDUM} "
    "FOR EACH STATEMENT EXECUTE FUNCTION nota_no_truncate()",
]
_PG_DROP = [
    f"DROP TRIGGER nota_proteger ON {_NOTE}",
    f"DROP TRIGGER anexo_proteger ON {_ADDENDUM}",
    f"DROP TRIGGER nota_no_truncate ON {_NOTE}",
    f"DROP TRIGGER anexo_no_truncate ON {_ADDENDUM}",
    "DROP FUNCTION nota_proteger()",
    "DROP FUNCTION anexo_proteger()",
    "DROP FUNCTION nota_no_truncate()",
]


def create_sql(vendor: str) -> list[str]:
    return {"sqlite": _SQLITE_CREATE, "postgresql": _PG_CREATE}[vendor]


def drop_sql(vendor: str) -> list[str]:
    return {"sqlite": _SQLITE_DROP, "postgresql": _PG_DROP}[vendor]


# --- Adjuntos de notas firmadas (fase 9a) ---
# Van aparte de los de arriba: la migración 0003 corre antes de que existan note_id y addendum_id.
# Un adjunto de nota firmada: no hay INSERT, ni UPDATE, ni DELETE salvo ARCO. Ningún adjunto cambia
# de expediente, nota o anexo. Los sueltos, de borrador o de anexo sí se archivan (UPDATE).

_ATTACHMENT = "records_attachment"
_ATTACHMENT_MESSAGE = "adjunto de nota firmada: no se modifica"


def _signed(row: str) -> str:
    return f"EXISTS (SELECT 1 FROM records_note n WHERE n.id = {row}.note_id AND n.signed_at IS NOT NULL)"  # noqa: S608  # nosec B608  # sin entrada externa


def _moved(distinct: str) -> str:
    return " OR ".join(f"NEW.{c} {distinct} OLD.{c}" for c in ("record_id", "note_id", "addendum_id"))


_ATTACHMENT_SQLITE_CREATE = [
    f"CREATE TRIGGER adjunto_firmado_no_insert BEFORE INSERT ON {_ATTACHMENT} WHEN {_signed('NEW')} "
    f"BEGIN SELECT RAISE(ABORT, '{_ATTACHMENT_MESSAGE}'); END",
    f"CREATE TRIGGER adjunto_firmado_no_update BEFORE UPDATE ON {_ATTACHMENT} "
    f"WHEN {_signed('OLD')} OR {_moved('IS NOT')} "
    f"BEGIN SELECT RAISE(ABORT, '{_ATTACHMENT_MESSAGE}'); END",
    f"CREATE TRIGGER adjunto_firmado_no_delete BEFORE DELETE ON {_ATTACHMENT} "
    f"WHEN {_signed('OLD')} AND NOT {_RECORD_BLOCKED} "
    f"BEGIN SELECT RAISE(ABORT, '{_ATTACHMENT_MESSAGE}'); END",
]
_ATTACHMENT_SQLITE_DROP = [
    "DROP TRIGGER adjunto_firmado_no_insert",
    "DROP TRIGGER adjunto_firmado_no_update",
    "DROP TRIGGER adjunto_firmado_no_delete",
]

_ATTACHMENT_PG_CREATE = [
    "CREATE FUNCTION adjunto_proteger() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
    f"IF TG_OP = 'INSERT' THEN IF {_signed('NEW')} THEN RAISE EXCEPTION '{_ATTACHMENT_MESSAGE}'; END IF; "
    "RETURN NEW; END IF; "
    f"IF TG_OP = 'UPDATE' AND ({_signed('OLD')} OR {_moved('IS DISTINCT FROM')}) THEN "
    f"RAISE EXCEPTION '{_ATTACHMENT_MESSAGE}'; END IF; "
    f"IF TG_OP = 'DELETE' AND {_signed('OLD')} AND NOT {_RECORD_BLOCKED} THEN "
    f"RAISE EXCEPTION '{_ATTACHMENT_MESSAGE}'; END IF; "
    "IF TG_OP = 'DELETE' THEN RETURN OLD; END IF; RETURN NEW; END; $$",
    f"CREATE TRIGGER adjunto_proteger BEFORE INSERT OR UPDATE OR DELETE ON {_ATTACHMENT} "
    "FOR EACH ROW EXECUTE FUNCTION adjunto_proteger()",
    # Usa la función de la migración 0003: TRUNCATE no dispara los triggers por fila.
    f"CREATE TRIGGER adjunto_no_truncate BEFORE TRUNCATE ON {_ATTACHMENT} "
    "FOR EACH STATEMENT EXECUTE FUNCTION nota_no_truncate()",
]
_ATTACHMENT_PG_DROP = [
    f"DROP TRIGGER adjunto_proteger ON {_ATTACHMENT}",
    f"DROP TRIGGER adjunto_no_truncate ON {_ATTACHMENT}",
    "DROP FUNCTION adjunto_proteger()",
]


def attachment_create_sql(vendor: str) -> list[str]:
    return {"sqlite": _ATTACHMENT_SQLITE_CREATE, "postgresql": _ATTACHMENT_PG_CREATE}[vendor]


def attachment_drop_sql(vendor: str) -> list[str]:
    return {"sqlite": _ATTACHMENT_SQLITE_DROP, "postgresql": _ATTACHMENT_PG_DROP}[vendor]


# --- Consentimientos (fase 9b) ---
# Ningún UPDATE, salvo poner revoked_at una vez (de NULL a una fecha) sin tocar nada más. DELETE
# solo con la excepción ARCO. Cada columna nueva va aquí (lo revisa test_consents.py).
CONSENT_COLUMNS = (
    "id",
    "organization_id",
    "uid",
    "record_id",
    "kind",
    "method",
    "template_version_id",
    "text_sha256",
    "env",
    "attachment_uid",
    "author_id",
    "signed_at",
    "ip",
    "user_agent",
)
_CONSENT = "records_consent"
_CONSENT_MESSAGE = "consentimiento: no se modifica, solo se revoca una vez"
_CONSENT_BAD_UPDATE = "OLD.revoked_at IS NOT NULL OR NEW.revoked_at IS NULL OR " + " OR ".join(
    f"NEW.{c} {{distinct}} OLD.{c}" for c in CONSENT_COLUMNS
)

_CONSENT_SQLITE_CREATE = [
    f"CREATE TRIGGER consentimiento_no_update BEFORE UPDATE ON {_CONSENT} "
    f"WHEN {_CONSENT_BAD_UPDATE.format(distinct='IS NOT')} "
    f"BEGIN SELECT RAISE(ABORT, '{_CONSENT_MESSAGE}'); END",
    f"CREATE TRIGGER consentimiento_no_delete BEFORE DELETE ON {_CONSENT} WHEN NOT {_RECORD_BLOCKED} "
    f"BEGIN SELECT RAISE(ABORT, '{_CONSENT_MESSAGE}'); END",
]
_CONSENT_SQLITE_DROP = ["DROP TRIGGER consentimiento_no_update", "DROP TRIGGER consentimiento_no_delete"]

_CONSENT_PG_CREATE = [
    "CREATE FUNCTION consentimiento_proteger() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
    "IF TG_OP = 'DELETE' THEN "
    f"IF NOT {_RECORD_BLOCKED} THEN RAISE EXCEPTION '{_CONSENT_MESSAGE}'; END IF; RETURN OLD; END IF; "
    f"IF {_CONSENT_BAD_UPDATE.format(distinct='IS DISTINCT FROM')} THEN "
    f"RAISE EXCEPTION '{_CONSENT_MESSAGE}'; END IF; RETURN NEW; END; $$",
    f"CREATE TRIGGER consentimiento_proteger BEFORE UPDATE OR DELETE ON {_CONSENT} "
    "FOR EACH ROW EXECUTE FUNCTION consentimiento_proteger()",
    "CREATE FUNCTION consentimiento_no_truncate() RETURNS trigger LANGUAGE plpgsql AS "
    f"$$ BEGIN RAISE EXCEPTION '{_CONSENT_MESSAGE}'; END; $$",
    f"CREATE TRIGGER consentimiento_no_truncate BEFORE TRUNCATE ON {_CONSENT} "
    "FOR EACH STATEMENT EXECUTE FUNCTION consentimiento_no_truncate()",
]
_CONSENT_PG_DROP = [
    f"DROP TRIGGER consentimiento_proteger ON {_CONSENT}",
    f"DROP TRIGGER consentimiento_no_truncate ON {_CONSENT}",
    "DROP FUNCTION consentimiento_proteger()",
    "DROP FUNCTION consentimiento_no_truncate()",
]


def consent_create_sql(vendor: str) -> list[str]:
    return {"sqlite": _CONSENT_SQLITE_CREATE, "postgresql": _CONSENT_PG_CREATE}[vendor]


def consent_drop_sql(vendor: str) -> list[str]:
    return {"sqlite": _CONSENT_SQLITE_DROP, "postgresql": _CONSENT_PG_DROP}[vendor]
