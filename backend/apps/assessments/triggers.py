"""Triggers de resultados de pruebas: nadie los cambia, ni con SQL directo.

Nunca hay UPDATE. Hay DELETE solo si el expediente ya está marcado con `blocked_at`: así borra
la supresión ARCO (apps/records/signals.py), igual que con las notas firmadas.
"""

from apps.records.triggers import _RECORD_BLOCKED

_TABLE = "assessments_result"
_MESSAGE = "resultado de prueba: no se modifica"

_SQLITE_CREATE = [
    f"CREATE TRIGGER resultado_no_update BEFORE UPDATE ON {_TABLE} "
    f"BEGIN SELECT RAISE(ABORT, '{_MESSAGE}'); END",
    f"CREATE TRIGGER resultado_no_delete BEFORE DELETE ON {_TABLE} WHEN NOT {_RECORD_BLOCKED} "
    f"BEGIN SELECT RAISE(ABORT, '{_MESSAGE}'); END",
]
_SQLITE_DROP = ["DROP TRIGGER resultado_no_update", "DROP TRIGGER resultado_no_delete"]

_PG_CREATE = [
    "CREATE FUNCTION resultado_proteger() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN "
    f"IF TG_OP = 'UPDATE' OR NOT {_RECORD_BLOCKED} THEN RAISE EXCEPTION '{_MESSAGE}'; END IF; "
    "RETURN OLD; END; $$",
    f"CREATE TRIGGER resultado_proteger BEFORE UPDATE OR DELETE ON {_TABLE} "
    "FOR EACH ROW EXECUTE FUNCTION resultado_proteger()",
    # TRUNCATE no dispara los triggers por fila.
    "CREATE FUNCTION resultado_no_truncate() RETURNS trigger LANGUAGE plpgsql AS "
    f"$$ BEGIN RAISE EXCEPTION '{_MESSAGE}'; END; $$",
    f"CREATE TRIGGER resultado_no_truncate BEFORE TRUNCATE ON {_TABLE} "
    "FOR EACH STATEMENT EXECUTE FUNCTION resultado_no_truncate()",
]
_PG_DROP = [
    f"DROP TRIGGER resultado_proteger ON {_TABLE}",
    f"DROP TRIGGER resultado_no_truncate ON {_TABLE}",
    "DROP FUNCTION resultado_proteger()",
    "DROP FUNCTION resultado_no_truncate()",
]


def create_sql(vendor: str) -> list[str]:
    return {"sqlite": _SQLITE_CREATE, "postgresql": _PG_CREATE}[vendor]


def drop_sql(vendor: str) -> list[str]:
    return {"sqlite": _SQLITE_DROP, "postgresql": _PG_DROP}[vendor]
