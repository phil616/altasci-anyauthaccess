"""Operator-only database provisioning. Never called by the HTTP application."""

import re

from psycopg import sql
from sqlalchemy import text


def provision_runtime(connection, role, password):
    if not re.fullmatch(r"[a-z][a-z0-9_]{2,48}", role) or role.startswith("pg_"):
        raise ValueError("Invalid runtime role name")
    if len(password) < 24:
        raise ValueError("Runtime password must contain at least 24 characters")
    current = connection.scalar(text("SELECT current_user"))
    schema = connection.scalar(text("SELECT current_schema()"))
    if role in (current, "postgres", "anyauth_owner"):
        raise ValueError("Runtime role must be separate from the operator role")
    existing = connection.execute(
        text(
            "SELECT rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls FROM pg_roles WHERE rolname=:role"
        ),
        {"role": role},
    ).first()
    if existing and connection.scalar(
        text(
            "SELECT EXISTS(SELECT 1 FROM pg_auth_members WHERE member=(SELECT oid FROM pg_roles WHERE rolname=:role))"
        ),
        {"role": role},
    ):
        raise ValueError("Refusing to repurpose a role with inherited memberships")
    if existing and any(existing):
        raise ValueError("Refusing to repurpose a privileged database role")
    if existing:
        query = sql.SQL("ALTER ROLE {} LOGIN PASSWORD {}").format(
            sql.Identifier(role), sql.Literal(password)
        )
    else:
        query = sql.SQL(
            "CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD {}"
        ).format(sql.Identifier(role), sql.Literal(password))
    connection.exec_driver_sql(query.as_string())
    connection.exec_driver_sql(
        sql.SQL("GRANT USAGE ON SCHEMA {} TO {}")
        .format(sql.Identifier(schema), sql.Identifier(role))
        .as_string()
    )
    # Row locking requires UPDATE privilege; application writes remain constrained by its APIs.
    for table in (
        "subjects",
        "access_clients",
        "devices",
        "device_keys",
        "enrollments",
        "authorization_requests",
        "web_accounts",
    ):
        connection.exec_driver_sql(
            sql.SQL("GRANT SELECT, INSERT, UPDATE ON {}.{} TO {}")
            .format(sql.Identifier(schema), sql.Identifier(table), sql.Identifier(role))
            .as_string()
        )
    for table in ("authentication_proofs", "authorization_grants", "audit_logs"):
        connection.exec_driver_sql(
            sql.SQL("GRANT SELECT, INSERT ON {}.{} TO {}")
            .format(sql.Identifier(schema), sql.Identifier(table), sql.Identifier(role))
            .as_string()
        )
        connection.exec_driver_sql(
            sql.SQL("REVOKE UPDATE, DELETE ON {}.{} FROM {}")
            .format(sql.Identifier(schema), sql.Identifier(table), sql.Identifier(role))
            .as_string()
        )
    connection.exec_driver_sql(
        sql.SQL("GRANT SELECT, INSERT, UPDATE, DELETE ON {}.rate_limit_buckets TO {}")
        .format(sql.Identifier(schema), sql.Identifier(role))
        .as_string()
    )
    connection.exec_driver_sql(
        sql.SQL("GRANT SELECT, INSERT, UPDATE, DELETE ON {}.web_sessions TO {}")
        .format(sql.Identifier(schema), sql.Identifier(role))
        .as_string()
    )
    connection.exec_driver_sql(
        sql.SQL("GRANT SELECT ON {}.alembic_version TO {}")
        .format(sql.Identifier(schema), sql.Identifier(role))
        .as_string()
    )
    return {"runtime_role": role, "schema": schema}
