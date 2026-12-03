"""Real PostgreSQL startup upgrades, transaction rollback and multi-process serialization."""

import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url

from anyauth.server import schema as schema_module
from anyauth.server.config import Settings
from anyauth.server.keys import initialize_keys
from anyauth.server.main import create_app
from anyauth.server.models import Base
from anyauth.server.schema import (
    MigrationError,
    compare_server_default,
    current_schema_versions,
    expected_schema_version,
    migrate_database,
    migration_config,
)


@pytest.fixture
def database(tmp_path):
    url = os.getenv("TEST_DATABASE_URL") or Settings().database_url
    admin = create_engine(url, hide_parameters=True)
    schema = "startup_" + uuid.uuid4().hex
    with admin.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    isolated = make_url(url).update_query_dict(
        {"options": f"-csearch_path={schema}", "application_name": schema}
    )
    settings = Settings(
        _env_file=None,
        app_env="test",
        database_url=isolated.render_as_string(hide_password=False),
        server_private_key=tmp_path / "private.pem",
        server_public_key=tmp_path / "public.pem",
    )
    initialize_keys(settings)
    engine = create_engine(isolated, hide_parameters=True)
    try:
        yield SimpleNamespace(settings=settings, engine=engine, admin=admin, schema=schema)
    finally:
        engine.dispose()
        with admin.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


def upgrade_to(database, revision):
    with database.engine.begin() as connection:
        config = schema_module.migration_config()
        config.attributes["connection"] = connection
        command.upgrade(config, revision)


def test_default_startup_initializes_empty_database_without_seeding_accounts(database):
    for _ in range(2):
        with TestClient(create_app(database.settings)) as client:
            assert client.get("/healthz/ready").status_code == 200
            assert client.get("/").status_code == 404
    with database.engine.connect() as connection:
        assert current_schema_versions(connection) == (expected_schema_version(),)
        assert connection.scalar(text("SELECT count(*) FROM subjects")) == 0
        assert connection.scalar(text("SELECT count(*) FROM web_accounts")) == 0


def test_initialization_matches_current_models_and_default_policies(database):
    assert expected_schema_version() == "initial"
    result = migrate_database(database.settings.database_url)
    assert result.previous == () and result.current == "initial" and result.changed
    with database.engine.connect() as connection:
        assert set(inspect(connection).get_table_names()) == set(Base.metadata.tables) | {
            "alembic_version"
        }
        context = MigrationContext.configure(
            connection,
            opts={"compare_type": True, "compare_server_default": compare_server_default},
        )
        assert compare_metadata(context, Base.metadata) == []
        checks = {
            check["name"]
            for check in inspect(connection).get_check_constraints("authorization_requests")
        }
        assert "ck_request_auth_level" in checks
        connection.execute(
            text(
                "ALTER TABLE access_clients ALTER COLUMN token_expires_at SET DEFAULT (clock_timestamp() + interval '60 days')"
            )
        )
        differences = compare_metadata(context, Base.metadata)
        assert len(differences) == 1
        assert differences[0][0][:4] == (
            "modify_default",
            None,
            "access_clients",
            "token_expires_at",
        )
        connection.rollback()
    client_id = uuid.uuid4()
    with database.engine.begin() as connection:
        connection.execute(
            text("""INSERT INTO access_clients
            (id, name, token_hash, allowed_subjects, allowed_actions, enabled)
            VALUES (:id, 'defaults', :token, '[]', '[]', true)"""),
            {"id": client_id, "token": "d" * 43},
        )
        defaults = connection.execute(
            text(
                "SELECT allowed_methods, allowed_assurances, action_requirements, token_expires_at > clock_timestamp() FROM access_clients"
            )
        ).one()
        assert defaults == (["approval", "password", "biometric"], ["device_key"], {}, True)


def test_restarts_and_manual_initialization_preserve_data_and_policies(
    database, monkeypatch, capsys
):
    migrate_database(database.settings.database_url)
    subject_id, client_id = uuid.uuid4(), uuid.uuid4()
    with database.engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO subjects (id, username, display_name, enabled) VALUES (:id, 'owner', 'Owner', true)"
            ),
            {"id": subject_id},
        )
        connection.execute(
            text("""INSERT INTO access_clients
            (id, name, token_hash, allowed_subjects, allowed_actions, allowed_methods,
             allowed_assurances, action_requirements, token_expires_at, enabled)
            VALUES (:id, 'publisher', :token, '[]', '[]', '["approval"]',
                    '["device_key"]', '{"documents.publish":"bio"}', clock_timestamp() + interval '5 days', true)"""),
            {"id": client_id, "token": "x" * 43},
        )
        expires = connection.scalar(text("SELECT token_expires_at FROM access_clients"))
    for _ in range(2):
        with TestClient(create_app(database.settings)) as client:
            assert client.get("/healthz/ready").status_code == 200
    result = migrate_database(database.settings.database_url)
    assert result.previous == ("initial",) and result.changed is False
    from anyauth.server.cli import main as operator_cli

    monkeypatch.setattr("anyauth.server.cli.Settings", lambda: database.settings)
    monkeypatch.setattr(sys, "argv", ["anyauth", "migrate"])
    capsys.readouterr()
    for _ in range(2):
        operator_cli()
        assert json.loads(capsys.readouterr().out) == {"schema": "initial"}
    with database.engine.connect() as connection:
        assert (
            connection.scalar(text("SELECT id FROM subjects WHERE username='owner'")) == subject_id
        )
        assert connection.scalar(text("SELECT allowed_methods FROM access_clients")) == ["approval"]
        assert connection.scalar(text("SELECT action_requirements FROM access_clients")) == {
            "documents.publish": "bio"
        }
        assert connection.scalar(text("SELECT token_expires_at FROM access_clients")) == expires


@pytest.fixture
def repository_update(tmp_path, monkeypatch):
    directory = tmp_path / "migrations"
    shutil.copytree(
        migration_config().get_main_option("script_location"),
        directory,
        ignore=shutil.ignore_patterns("__pycache__"),
    )

    def configuration():
        config = Config()
        config.set_main_option("script_location", str(directory))
        return config

    monkeypatch.setattr(schema_module, "migration_config", configuration)
    (
        directory / "versions" / "subject_note.py"
    ).write_text('''"""A repository update used only by this isolated test."""
import sqlalchemy as sa
from alembic import op
revision = "subject_note"
down_revision = "initial"

def upgrade():
    op.add_column("subjects", sa.Column("note", sa.Text(), nullable=True))
    op.add_column("devices", sa.Column("note", sa.Text(), nullable=True))

def downgrade():
    op.drop_column("devices", "note")
    op.drop_column("subjects", "note")
''')
    expected_schema_version.cache_clear()
    try:
        yield directory
    finally:
        expected_schema_version.cache_clear()


def test_startup_applies_repository_updates_after_initialization(database, repository_update):
    upgrade_to(database, "initial")
    subject_id = uuid.uuid4()
    with database.engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO subjects (id, username, display_name, enabled) VALUES (:id, 'owner', 'Owner', true)"
            ),
            {"id": subject_id},
        )
    assert expected_schema_version() == "subject_note"
    with TestClient(create_app(database.settings)) as client:
        assert client.get("/healthz/ready").status_code == 200
    with database.engine.connect() as connection:
        assert current_schema_versions(connection) == ("subject_note",)
        assert (
            connection.scalar(text("SELECT id FROM subjects WHERE username='owner'")) == subject_id
        )
        assert (
            connection.scalar(text("SELECT note FROM subjects WHERE id=:id"), {"id": subject_id})
            is None
        )
    assert migrate_database(database.settings.database_url).changed is False


def test_manual_mode_requires_initialization_before_startup(database):
    database.settings.auto_migrate = False
    with pytest.raises(RuntimeError, match="AUTO_MIGRATE is disabled"):
        with TestClient(create_app(database.settings)):
            pytest.fail("An uninitialized schema must never serve requests")
    with database.engine.connect() as connection:
        assert current_schema_versions(connection) == ()
    migrate_database(database.settings.database_url)
    with TestClient(create_app(database.settings)) as client:
        assert client.get("/healthz/ready").status_code == 200


@pytest.mark.parametrize("revision", ["future_revision", "unrecognized-revision"])
def test_unknown_or_newer_database_revision_is_never_downgraded(database, revision):
    upgrade_to(database, "head")
    with database.engine.begin() as connection:
        connection.execute(
            text("UPDATE alembic_version SET version_num=:revision"), {"revision": revision}
        )
    with pytest.raises(MigrationError, match="newer or unknown"):
        with TestClient(create_app(database.settings)):
            pytest.fail("An incompatible database must never serve requests")
    with database.engine.connect() as connection:
        assert current_schema_versions(connection) == (revision,)


def test_initialization_failure_rolls_back_all_new_tables_and_can_be_retried(database):
    # This table conflicts late in the initial script, after other CREATE statements.
    with database.engine.begin() as connection:
        connection.execute(text("CREATE TABLE web_accounts (id integer PRIMARY KEY)"))
        connection.execute(text("INSERT INTO web_accounts VALUES (1)"))
    with pytest.raises(MigrationError, match="Database migration failed"):
        with TestClient(create_app(database.settings)):
            pytest.fail("A failed initialization must stop startup")
    with database.engine.begin() as connection:
        assert current_schema_versions(connection) == ()
        assert inspect(connection).get_table_names() == ["web_accounts"]
        assert connection.scalar(text("SELECT id FROM web_accounts")) == 1
        connection.execute(text("DROP TABLE web_accounts"))
    with TestClient(create_app(database.settings)) as client:
        assert client.get("/healthz/ready").status_code == 200


def test_repository_update_failure_rolls_back_ddl_and_version(database, repository_update):
    upgrade_to(database, "initial")
    with database.engine.begin() as connection:
        connection.execute(text("ALTER TABLE devices ADD COLUMN note text"))
    with pytest.raises(MigrationError, match="Database migration failed"):
        with TestClient(create_app(database.settings)):
            pytest.fail("A failed update must stop startup")
    with database.engine.begin() as connection:
        assert current_schema_versions(connection) == ("initial",)
        assert "note" not in {
            column["name"] for column in inspect(connection).get_columns("subjects")
        }
        connection.execute(text("ALTER TABLE devices DROP COLUMN note"))
    with TestClient(create_app(database.settings)) as client:
        assert client.get("/healthz/ready").status_code == 200


def test_unversioned_existing_tables_are_preserved_without_guessing_a_revision(database):
    with database.engine.begin() as connection:
        connection.execute(text("CREATE TABLE subjects (id integer PRIMARY KEY)"))
        connection.execute(text("INSERT INTO subjects VALUES (1)"))
    with pytest.raises(MigrationError):
        with TestClient(create_app(database.settings)):
            pytest.fail("Unversioned existing tables must not be stamped as current")
    with database.engine.connect() as connection:
        assert current_schema_versions(connection) == ()
        assert connection.scalar(text("SELECT id FROM subjects")) == 1
        assert not inspect(connection).has_table("access_clients")


def test_migration_lock_wait_is_bounded_and_retry_releases_connections(database):
    with database.engine.begin() as connection:
        connection.execute(text("SELECT pg_advisory_xact_lock(hashtext('anyauth:migrations'))"))
        with ThreadPoolExecutor(max_workers=1) as executor:
            task = executor.submit(
                migrate_database, database.settings.database_url, timeout_seconds=1
            )
            with pytest.raises(MigrationError, match="Database migration failed"):
                task.result(timeout=5)
    assert migrate_database(database.settings.database_url).changed is True


def test_four_processes_wait_for_one_database_migration_and_all_start(database):
    script = """
import json, os, sys
from fastapi.testclient import TestClient
from anyauth.server.config import Settings
from anyauth.server.main import create_app
try:
    settings = Settings(_env_file=None, **json.loads(os.environ['ANYAUTH_STARTUP_TEST']))
    with TestClient(create_app(settings)) as client:
        assert client.get('/healthz/ready').status_code == 200
    print('ready')
except Exception as error:
    print(type(error).__name__)
    sys.exit(1)
"""
    children = []
    try:
        with database.engine.begin() as connection:
            connection.execute(text("SELECT pg_advisory_xact_lock(hashtext('anyauth:migrations'))"))
            env = {**os.environ, "ANYAUTH_STARTUP_TEST": database.settings.model_dump_json()}
            children = [
                subprocess.Popen(
                    [sys.executable, "-c", script],
                    env=env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                )
                for _ in range(4)
            ]
            deadline = time.monotonic() + 20
            with database.admin.connect() as monitor:
                while time.monotonic() < deadline:
                    waiting = monitor.scalar(
                        text(
                            "SELECT count(*) FROM pg_stat_activity WHERE application_name=:name AND wait_event='advisory'"
                        ),
                        {"name": database.schema},
                    )
                    if waiting == 4:
                        break
                    # pg_stat_activity snapshots otherwise remain stable for this transaction.
                    monitor.rollback()
                    time.sleep(0.05)
                else:
                    pytest.fail("All four processes must reach the migration lock")
        for child in children:
            stdout, stderr = child.communicate(timeout=30)
            assert child.returncode == 0, f"Startup failed: {stdout} {stderr}"
            assert stdout.strip() == "ready"
        with database.engine.connect() as connection:
            assert current_schema_versions(connection) == (expected_schema_version(),)
            assert connection.scalar(text("SELECT count(*) FROM alembic_version")) == 1
    finally:
        for child in children:
            if child.poll() is None:
                child.kill()
            child.communicate(timeout=10)
