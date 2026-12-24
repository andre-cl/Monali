"""SQL de los triggers que hacen una tabla de solo inserción, por motor de base de datos.

La bitácora los usa con sus nombres de siempre (`audit_*`); otras tablas de solo inserción
(versiones de plantillas) pasan su propia tabla y prefijo.
"""


def create_sql(vendor: str, table: str = "audit_auditevent", prefix: str = "audit") -> list[str]:
    message = f"{table} es de solo insercion"
    return {
        "sqlite": [
            f"CREATE TRIGGER {prefix}_no_update BEFORE UPDATE ON {table} "
            f"BEGIN SELECT RAISE(ABORT, '{message}'); END",
            f"CREATE TRIGGER {prefix}_no_delete BEFORE DELETE ON {table} "
            f"BEGIN SELECT RAISE(ABORT, '{message}'); END",
        ],
        "postgresql": [
            f"CREATE FUNCTION {prefix}_block() RETURNS trigger LANGUAGE plpgsql AS "
            f"$$ BEGIN RAISE EXCEPTION '{message}'; END; $$",
            f"CREATE TRIGGER {prefix}_no_change BEFORE UPDATE OR DELETE ON {table} "
            f"FOR EACH ROW EXECUTE FUNCTION {prefix}_block()",
            # TRUNCATE no dispara los triggers por fila; necesita el suyo.
            f"CREATE TRIGGER {prefix}_no_truncate BEFORE TRUNCATE ON {table} "
            f"FOR EACH STATEMENT EXECUTE FUNCTION {prefix}_block()",
        ],
    }[vendor]


def drop_sql(vendor: str, table: str = "audit_auditevent", prefix: str = "audit") -> list[str]:
    return {
        "sqlite": [f"DROP TRIGGER {prefix}_no_update", f"DROP TRIGGER {prefix}_no_delete"],
        "postgresql": [
            f"DROP TRIGGER {prefix}_no_change ON {table}",
            f"DROP TRIGGER {prefix}_no_truncate ON {table}",
            f"DROP FUNCTION {prefix}_block()",
        ],
    }[vendor]
