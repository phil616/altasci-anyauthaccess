import os
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore", hide_input_in_errors=True)
    app_env: Literal["production", "development", "test"] = "production"
    database_url: str = Field(default="", repr=False)
    server_issuer: str = "anyauth"
    server_private_key: Path = Path("var/keys/server-private.pem")
    server_public_key: Path = Path("var/keys/server-public.pem")
    server_private_key_password: str | None = Field(default=None, repr=False)
    verification_keys_dir: Path | None = None
    allowed_hosts: list[str] = Field(
        default_factory=lambda: ["localhost", "127.0.0.1", "10.0.2.2", "testserver"]
    )
    public_url: str | None = None
    web_origins: list[str] = Field(default_factory=list)
    enable_mock_authentication: bool = False
    android_require_key_attestation: bool = False
    android_attestation_roots_dir: Path | None = None
    auto_migrate: bool = True
    migration_timeout_seconds: int = Field(default=300, ge=1, le=3600)
    request_ttl_seconds: int = Field(default=120, ge=1, le=300)
    enrollment_ttl_seconds: int = Field(default=300, ge=1, le=600)
    grant_ttl_seconds: int = Field(default=30, ge=1, le=60)
    client_token_ttl_days: int = Field(default=30, ge=1, le=365)
    device_token_ttl_days: int = Field(default=30, ge=1, le=90)
    max_pending_requests: int = Field(default=100, ge=1, le=1000)
    request_body_limit: int = Field(default=65536, ge=4096, le=1048576)
    rate_limit_per_minute: int = Field(default=120, ge=1, le=10000)
    enrollment_rate_limit_per_minute: int = Field(default=10, ge=1, le=1000)
    db_statement_timeout_ms: int = Field(default=10000, ge=1000, le=60000)
    db_lock_timeout_ms: int = Field(default=3000, ge=100, le=10000)
    db_pool_size: int = Field(default=5, ge=1, le=50)
    db_max_overflow: int = Field(default=5, ge=0, le=50)
    web_session_hours: int = Field(default=8, ge=1, le=24)
    web_idle_minutes: int = Field(default=30, ge=5, le=120)
    web_login_per_minute: int = Field(default=5, ge=1, le=20)
    log_level: Literal["INFO", "WARNING", "ERROR", "DEBUG"] = "INFO"

    @classmethod
    def settings_customise_sources(
        cls, settings_cls, init_settings, env_settings, dotenv_settings, file_secret_settings
    ):
        # Constructor values support embedding/tests; deployments read process environment only.
        return init_settings, env_settings

    @property
    def production(self):
        return self.app_env == "production"

    @model_validator(mode="after")
    def validate_security(self):
        if not self.database_url.startswith("postgresql+psycopg://"):
            raise ValueError("DATABASE_URL must configure PostgreSQL with psycopg")
        origins = []
        for origin in self.web_origins:
            parsed_origin = urlsplit(origin)
            try:
                parsed_origin.port
            except ValueError:
                raise ValueError("WEB_ORIGINS must contain valid origins") from None
            if (
                parsed_origin.scheme not in ("http", "https")
                or not parsed_origin.hostname
                or "*" in origin
                or parsed_origin.username is not None
                or parsed_origin.password is not None
                or parsed_origin.path not in ("", "/")
                or parsed_origin.query
                or parsed_origin.fragment
                or any(character.isspace() for character in origin)
                or (self.production and parsed_origin.scheme != "https")
            ):
                raise ValueError("WEB_ORIGINS must contain explicit HTTPS origins in production")
            origins.append(origin.rstrip("/"))
        self.web_origins = list(dict.fromkeys(origins))
        if self.production:
            if self.enable_mock_authentication:
                raise ValueError("Mock authentication is forbidden in production")
            parsed = urlsplit(self.public_url or "")
            if (
                parsed.scheme != "https"
                or not parsed.hostname
                or parsed.username is not None
                or parsed.password is not None
                or parsed.query
                or parsed.fragment
            ):
                raise ValueError("PUBLIC_URL must be an HTTPS origin in production")
            if parsed.path not in ("", "/"):
                raise ValueError("PUBLIC_URL must not include a path")
            self.public_url = self.public_url.rstrip("/")
            if not self.allowed_hosts or any("*" in host for host in self.allowed_hosts):
                raise ValueError("Production ALLOWED_HOSTS must be explicit hostnames")
            if parsed.hostname not in self.allowed_hosts:
                raise ValueError("PUBLIC_URL hostname must appear in ALLOWED_HOSTS")
            if any(
                secret in self.database_url
                for secret in ("dev-password", ":postgres@", ":password@")
            ):
                raise ValueError("Development database credentials are forbidden in production")
            password = make_url(self.database_url).password or ""
            if len(password) < 24:
                raise ValueError("Production database password must have at least 24 characters")
            if os.environ.get("FORWARDED_ALLOW_IPS") == "*":
                raise ValueError("Production proxy trust must list explicit proxy IP addresses")
            if self.server_issuer == "3a-mvp":
                raise ValueError("Set a production-specific SERVER_ISSUER")
        return self
