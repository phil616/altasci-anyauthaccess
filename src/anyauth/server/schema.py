"""Idempotent PostgreSQL initialization and repository updates for startup and the CLI."""

import logging
import re
import threading
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from alembic.util.exc import CommandError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from anyauth.server.database import make_engine

logger = logging.getLogger("anyauth.migrations")
# Alembic's environment proxies are process-global, including when tests host multiple apps.
_migration_lock = threading.Lock()


class MigrationError(ValueError):
    pass


def compare_server_default(
    context,
    inspected_column,
    metadata_column,
    inspected_default,
    metadata_default,
    rendered_default,
):
    # PostgreSQL's default comparison evaluates expressions. Two evaluations of
    # clock_timestamp() differ even when the DDL is identical, producing false updates.
    if inspected_default and rendered_default and "clock_timestamp()" in rendered_default:

        def normalize(expression):
            expression = expression.strip()
            while expression.startswith("(") and expression.endswith(")"):
                expression = expression[1:-1].strip()
            expression = re.sub(
                r"\binterval\s*'([^']*)'", r"'\1'::interval", expression, flags=re.IGNORECASE
            )
            return re.sub(r"\s+", "", expression)

        return normalize(inspected_default) != normalize(rendered_default)
    return None


@dataclass(frozen=True)
class MigrationResult:
    previous: tuple[str, ...]
    current: str
    changed: bool


def migration_config():
    directory = Path(__file__).resolve().parents[1] / "migrations"
    if not directory.exists():
        directory = Path(__file__).resolve().parents[3] / "migrations"
    config = Config()
    config.set_main_option("script_location", str(directory))
    return config


@lru_cache(maxsize=1)
def expected_schema_version():
    heads = ScriptDirectory.from_config(migration_config()).get_heads()
    if len(heads) != 1:
        raise MigrationError("Application must contain exactly one migration head")
    return heads[0]


def current_schema_versions(connection):
    # Also handles a fresh database without alembic_version; no direct missing-table SELECT.
    return MigrationContext.configure(connection).get_current_heads()


def migrate_database(url, *, timeout_seconds=300):
    target = expected_schema_version()
    engine = make_engine(
        url,
        pool_size=1,
        max_overflow=0,
        statement_timeout_ms=timeout_seconds * 1000,
        lock_timeout_ms=timeout_seconds * 1000,
    )
    try:
        with _migration_lock, engine.begin() as connection:
            previous = current_schema_versions(connection)
            if previous == (target,):
                return MigrationResult(previous, target, False)
            # All workers and operator commands serialize schema changes on this transaction lock.
            connection.execute(text("SELECT pg_advisory_xact_lock(hashtext('anyauth:migrations'))"))
            previous = current_schema_versions(connection)
            if previous == (target,):
                return MigrationResult(previous, target, False)
            scripts = ScriptDirectory.from_config(migration_config())
            known = {revision.revision for revision in scripts.walk_revisions()}
            if len(previous) > 1 or any(revision not in known for revision in previous):
                raise MigrationError(
                    "Database revision is newer or unknown to this application; "
                    "use a matching application image. Automatic downgrade is disabled"
                )
            logger.info("Database migration starting: %s -> %s", previous or "empty", target)
            config = migration_config()
            config.attributes["connection"] = connection
            command.upgrade(config, target)
            if current_schema_versions(connection) != (target,):
                raise MigrationError("Database revision did not reach the application target")
        # Completion is logged only after the encompassing transaction has committed.
        logger.info("Database migration committed: %s", target)
        return MigrationResult(previous, target, True)
    except (SQLAlchemyError, CommandError) as error:
        # DB exceptions may contain SQL, parameters or connection credentials.
        raise MigrationError(
            f"Database migration failed ({type(error).__name__}); check database connectivity, "
            "DDL permissions and migration logs. Run anyauth migrate with a migration "
            "account if the runtime account cannot change the schema"
        ) from None
    finally:
        engine.dispose()
