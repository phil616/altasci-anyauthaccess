import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Identity:
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Subject(Identity, Base):
    __tablename__ = "subjects"
    username: Mapped[str] = mapped_column(String(100), unique=True)
    display_name: Mapped[str] = mapped_column(String(200))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class AccessClient(Identity, Base):
    __tablename__ = "access_clients"
    name: Mapped[str] = mapped_column(String(200), unique=True)
    token_hash: Mapped[str] = mapped_column(String(43), unique=True)
    allowed_subjects: Mapped[list] = mapped_column(JSONB)
    allowed_actions: Mapped[list] = mapped_column(JSONB)
    action_requirements: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    token_expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("clock_timestamp() + interval '30 days'")
    )
    allowed_methods: Mapped[list] = mapped_column(
        JSONB,
        default=lambda: ["approval", "password", "biometric"],
        server_default='["approval", "password", "biometric"]',
    )
    allowed_assurances: Mapped[list] = mapped_column(
        JSONB, default=lambda: ["device_key"], server_default='["device_key"]'
    )


class Device(Identity, Base):
    __tablename__ = "devices"
    subject_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("subjects.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    platform: Mapped[str] = mapped_column(String(100))
    token_hash: Mapped[str] = mapped_column(String(43), unique=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    token_expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("clock_timestamp() + interval '30 days'")
    )


class DeviceKey(Identity, Base):
    __tablename__ = "device_keys"
    __table_args__ = (UniqueConstraint("device_id", "capability"),)
    device_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("devices.id"), index=True)
    capability: Mapped[str] = mapped_column(String(100))
    algorithm: Mapped[str] = mapped_column(String(20), default="ES256")
    public_key_pem: Mapped[str] = mapped_column(Text)
    public_key_sha256: Mapped[str] = mapped_column(String(43), unique=True)
    assurance: Mapped[str] = mapped_column(String(30), default="simulated")
    attestation: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Enrollment(Identity, Base):
    __tablename__ = "enrollments"
    subject_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("subjects.id"))
    token_hash: Mapped[str] = mapped_column(String(43), unique=True)
    challenge: Mapped[str] = mapped_column(String(43))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuthorizationRequest(Identity, Base):
    __tablename__ = "authorization_requests"
    __table_args__ = (
        UniqueConstraint("client_id", "client_nonce"),
        CheckConstraint(
            "required_level IN ('confirm','password','bio')", name="ck_request_auth_level"
        ),
        CheckConstraint(
            "status IN ('pending','approved','denied','expired','cancelled','consumed')"
        ),
        Index("ix_requests_pending", "subject_id", "status", "expires_at"),
    )
    client_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("access_clients.id"))
    subject_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("subjects.id"))
    action: Mapped[str] = mapped_column(String(100))
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text)
    context: Mapped[dict] = mapped_column(JSONB)
    required_method: Mapped[str] = mapped_column(String(100))
    required_level: Mapped[str] = mapped_column(
        String(20), default="confirm", server_default="confirm"
    )
    required_assurance: Mapped[str] = mapped_column(
        String(30), default="device_key", server_default="device_key"
    )
    client_nonce: Mapped[str] = mapped_column(String(43))
    challenge: Mapped[str] = mapped_column(String(43))
    binding_code: Mapped[str] = mapped_column(String(6))
    request_jws: Mapped[str] = mapped_column(Text)
    request_hash: Mapped[str] = mapped_column(String(43))
    status: Mapped[str] = mapped_column(String(20), default="pending")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuthenticationProof(Identity, Base):
    __tablename__ = "authentication_proofs"
    request_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("authorization_requests.id"), unique=True
    )
    device_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("devices.id"))
    key_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("device_keys.id"))
    proof_jws: Mapped[str] = mapped_column(Text)
    decision: Mapped[str] = mapped_column(String(20))


class AuthorizationGrant(Base):
    __tablename__ = "authorization_grants"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    request_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("authorization_requests.id"), unique=True
    )
    grant_jws: Mapped[str] = mapped_column(Text)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AuditLog(Identity, Base):
    __tablename__ = "audit_logs"
    event_type: Mapped[str] = mapped_column(String(100))
    actor_type: Mapped[str] = mapped_column(String(30))
    actor_id: Mapped[str | None] = mapped_column(String(100))
    request_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("authorization_requests.id"))
    details: Mapped[dict] = mapped_column(JSONB, default=dict)


class RateLimitBucket(Base):
    __tablename__ = "rate_limit_buckets"
    bucket: Mapped[str] = mapped_column(String(64), primary_key=True)
    window: Mapped[int] = mapped_column(primary_key=True)
    count: Mapped[int] = mapped_column(default=1)
    __table_args__ = (Index("ix_rate_limit_window", "window"),)


class WebAccount(Identity, Base):
    __tablename__ = "web_accounts"
    __table_args__ = (CheckConstraint("role IN ('admin','user')"),)
    subject_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("subjects.id"), unique=True)
    role: Mapped[str] = mapped_column(String(20), default="user", server_default="user")
    password_hash: Mapped[str] = mapped_column(Text)
    must_change_password: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false")
    )
    password_changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class WebSession(Identity, Base):
    __tablename__ = "web_sessions"
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("web_accounts.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(43), unique=True)
    user_agent: Mapped[str] = mapped_column(String(200), default="")
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
