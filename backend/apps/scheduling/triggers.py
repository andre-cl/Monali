"""Sin choques de sala ni de terapeuta, garantizado por la base.

La aplicación revisa antes (para dar un 409 con motivo), pero dos peticiones al mismo tiempo
pueden pasar las dos esa revisión. Lo que las detiene es esto:

- PostgreSQL: restricciones EXCLUDE con btree_gist sobre (sala, rango) y (terapeuta, rango).
  La segunda transacción espera a la primera y falla con IntegrityError.
- SQLite: triggers que abortan si hay traslape. SQLite tiene un solo escritor a la vez, así
  que el SELECT del trigger ve todo lo confirmado.

Las citas canceladas no cuentan. Los rangos son [inicio, fin): una cita puede empezar justo
cuando termina otra.
"""

_TABLE = "scheduling_appointment"
_OVERLAP = (
    "EXISTS (SELECT 1 FROM scheduling_appointment a WHERE a.status <> 'cancelada' AND a.id <> NEW.id "
    'AND a."start" < NEW."end" AND NEW."start" < a."end" '
    "AND (a.therapist_id = NEW.therapist_id OR (NEW.room_id IS NOT NULL AND a.room_id = NEW.room_id)))"
)
_MESSAGE = "cita: choque de sala o de terapeuta"

_SQLITE_CREATE = [
    f"CREATE TRIGGER cita_sin_choque_insert BEFORE INSERT ON {_TABLE} "
    f"WHEN NEW.status <> 'cancelada' AND {_OVERLAP.replace('AND a.id <> NEW.id ', '')} "
    f"BEGIN SELECT RAISE(ABORT, '{_MESSAGE}'); END",
    f"CREATE TRIGGER cita_sin_choque_update BEFORE UPDATE ON {_TABLE} "
    f"WHEN NEW.status <> 'cancelada' AND {_OVERLAP} "
    f"BEGIN SELECT RAISE(ABORT, '{_MESSAGE}'); END",
]
_SQLITE_DROP = ["DROP TRIGGER cita_sin_choque_insert", "DROP TRIGGER cita_sin_choque_update"]

_PG_CREATE = [
    # btree_gist es "trusted" desde PostgreSQL 13: el dueño de la base puede crearla.
    "CREATE EXTENSION IF NOT EXISTS btree_gist",
    f"ALTER TABLE {_TABLE} ADD CONSTRAINT cita_sin_choque_sala EXCLUDE USING gist "
    '(room_id WITH =, tstzrange("start", "end") WITH &&) '
    "WHERE (status <> 'cancelada' AND room_id IS NOT NULL)",
    f"ALTER TABLE {_TABLE} ADD CONSTRAINT cita_sin_choque_terapeuta EXCLUDE USING gist "
    '(therapist_id WITH =, tstzrange("start", "end") WITH &&) '
    "WHERE (status <> 'cancelada')",
]
_PG_DROP = [
    f"ALTER TABLE {_TABLE} DROP CONSTRAINT cita_sin_choque_sala",
    f"ALTER TABLE {_TABLE} DROP CONSTRAINT cita_sin_choque_terapeuta",
]


def create_sql(vendor: str) -> list[str]:
    return {"sqlite": _SQLITE_CREATE, "postgresql": _PG_CREATE}[vendor]


def drop_sql(vendor: str) -> list[str]:
    return {"sqlite": _SQLITE_DROP, "postgresql": _PG_DROP}[vendor]
