"""Isolated PostgreSQL and application fixtures; no simulated users or default credentials."""

import os
import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from anyauth.server.config import Settings
from anyauth.server.database import make_engine, session_factory
from anyauth.server.keys import initialize_keys
from anyauth.server.main import create_app
from anyauth.server.schema import migrate_database


@pytest.fixture
def env(tmp_path):
    url = os.getenv("TEST_DATABASE_URL") or Settings().database_url
    schema = "test_anyauth_" + uuid.uuid4().hex
    admin = create_engine(url, hide_parameters=True)
    with admin.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    isolated = make_url(url).update_query_dict({"options": f"-csearch_path={schema}"})
    settings = Settings(
        _env_file=None,
        database_url=isolated.render_as_string(hide_password=False),
        app_env="test",
        server_issuer="anyauth-test",
        server_private_key=tmp_path / "server.pem",
        server_public_key=tmp_path / "public.pem",
    )
    engine = make_engine(settings.database_url)
    try:
        initialize_keys(settings)
        migrate_database(settings.database_url)
        app = create_app(settings)
        with TestClient(app) as http:
            yield SimpleNamespace(
                settings=settings,
                sessions=session_factory(engine),
                http=http,
                app=app,
                tmp_path=tmp_path,
            )
    finally:
        engine.dispose()
        with admin.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()
