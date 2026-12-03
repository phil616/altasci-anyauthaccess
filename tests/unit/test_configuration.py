"""Runtime configuration comes from environment, never discovered configuration files."""

import pytest

from anyauth.server.config import Settings
from anyauth.server.keys import SigningKeys, initialize_keys


@pytest.mark.parametrize(
    "origin",
    [
        "*",
        "null",
        "https://*.example.com",
        "https://user@example.com",
        "https://example.com/path",
        "https://example.com?x=1",
        "https://example.com#x",
        "https://example.com:bad",
        "https://exa mple.com",
    ],
)
def test_browser_origins_reject_ambiguous_or_untrusted_values(origin):
    with pytest.raises(ValueError):
        Settings(
            app_env="test",
            database_url="postgresql+psycopg://test:test@localhost/test",
            web_origins=[origin],
        )


def test_browser_origins_are_explicit_and_normalized(monkeypatch):
    monkeypatch.delenv("WEB_ORIGINS", raising=False)
    settings = Settings(
        app_env="test",
        database_url="postgresql+psycopg://test:test@localhost/test",
        web_origins=["https://anyauth.example.com/", "https://anyauth.example.com"],
    )
    assert settings.web_origins == ["https://anyauth.example.com"]
    assert Settings(app_env="test", database_url=settings.database_url).web_origins == []


@pytest.mark.parametrize("source", [".env", "explicit.env", "database-url"])
def test_environment_is_authoritative(tmp_path, monkeypatch, source):
    monkeypatch.chdir(tmp_path)
    url = "postgresql+psycopg://operator:environment-password@localhost/anyauth"
    (tmp_path / source).write_text("DATABASE_URL=not-the-environment\nAPP_ENV=production\n")
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("ANYAUTH_ENV_FILE", str(tmp_path / source))
    monkeypatch.setenv("DATABASE_URL_FILE", str(tmp_path / source))
    settings = Settings()
    assert settings.database_url == url
    assert settings.app_env == "test"
    assert "environment-password" not in repr(settings)
    monkeypatch.delenv("DATABASE_URL")
    with pytest.raises(ValueError, match="DATABASE_URL must configure"):
        Settings()


def test_encrypted_signing_identity_uses_environment_password(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://unused:unused@localhost/unused")
    monkeypatch.setenv("SERVER_PRIVATE_KEY_PASSWORD", "test-only encryption password")
    monkeypatch.setenv("SERVER_PRIVATE_KEY", str(tmp_path / "private.pem"))
    monkeypatch.setenv("SERVER_PUBLIC_KEY", str(tmp_path / "public.pem"))
    settings = Settings()
    identity = initialize_keys(settings)
    assert SigningKeys(settings).kid == identity["kid"]
    assert "test-only encryption password" not in repr(settings)
    monkeypatch.setenv("SERVER_PRIVATE_KEY_PASSWORD", "wrong password")
    with pytest.raises(ValueError):
        SigningKeys(Settings())


def test_cnb_backend_runtime_interface():
    """Deployment passes the backend origin and the separate browser origin explicitly."""
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    pipeline_path = root / ".cnb.yml"
    if not pipeline_path.exists():
        pipeline_path = root / ".cnb.yml.disable"
    pipeline = pipeline_path.read_bytes()
    names = set(re.findall(rb"-e\s+[\"\x27]?([A-Z][A-Z0-9_]*)", pipeline))
    supported = {name.upper().encode() for name in Settings.model_fields}
    assert names - supported == {b"FORWARDED_ALLOW_IPS"}
    assert {b"PUBLIC_URL", b"WEB_ORIGINS", b"SERVER_PRIVATE_KEY", b"SERVER_PUBLIC_KEY"} <= names
    assert b"--env-file /opt/altasci-aaa/backend.env" in pipeline
    assert b"PUBLIC_URL=https://anyauth-api.example.com" in pipeline
    assert b'WEB_ORIGINS=["https://anyauth.example.com"]' in pipeline
