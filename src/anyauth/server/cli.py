"""Privileged operator CLI. No default users, clients, credentials, or business actions."""

import argparse
import getpass
import json
import sys
import uuid
from datetime import timedelta
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy import delete, select, update
from sqlalchemy.exc import SQLAlchemyError

from anyauth.protocol.crypto import digest, random_token, secure_write
from anyauth.protocol.levels import LEVELS, REAL_METHODS
from anyauth.protocol.models import METHODS
from anyauth.server import service
from anyauth.server.config import Settings
from anyauth.server.database import db_now, make_engine, session_factory
from anyauth.server.keys import SigningKeys, initialize_keys
from anyauth.server.models import (
    AccessClient,
    AuditLog,
    AuthorizationRequest,
    Device,
    DeviceKey,
    Enrollment,
    RateLimitBucket,
    Subject,
)
from anyauth.server.schema import (
    current_schema_versions,
    expected_schema_version,
    migrate_database,
)
from anyauth.server.schema import migration_config as migration_config


def find_subject(s, ref):
    row = s.scalar(select(Subject).where(Subject.username == ref))
    if row is None:
        try:
            row = s.get(Subject, uuid.UUID(ref))
        except ValueError:
            pass
    if row is None:
        raise ValueError("Subject not found; use username or UUID")
    return row


def create_enrollment(s, subject, ttl=300, *, actor_type="operator", actor_id=None):
    if not subject.enabled:
        raise ValueError("Subject disabled")
    token = random_token()
    e = Enrollment(
        subject_id=subject.id,
        token_hash=digest(token),
        challenge=random_token(),
        expires_at=db_now(s) + timedelta(seconds=ttl),
    )
    s.add(e)
    s.flush()
    service.audit(
        s,
        "enrollment.created",
        actor_type,
        actor_id or getpass.getuser(),
        subject_id=str(subject.id),
    )
    return {
        "enrollment_id": str(e.id),
        "subject_id": str(subject.id),
        "enrollment_token": token,
        "expires_at": e.expires_at.isoformat(),
    }


def main():
    parser = argparse.ArgumentParser(description="AnyAuth operator administration")
    parser.add_argument("--output", type=Path, help="Write result to an owner-only file")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("keys-init", help="Create persistent signing identity; no account seeding")
    sub.add_parser(
        "keys-export", help="Export public signing key manifest through a trusted channel"
    )
    sub.add_parser("migrate")
    p = sub.add_parser("db-provision-runtime")
    p.add_argument("--role", required=True)
    p.add_argument("--password-file", type=Path, required=True)
    sub.add_parser("check", help="Validate configuration, key files and database revision")
    p = sub.add_parser("subject-create")
    p.add_argument("--username", required=True)
    p.add_argument("--display-name")
    p = sub.add_parser("subject-disable")
    p.add_argument("--subject", required=True)
    p = sub.add_parser("client-create")
    p.add_argument("--name", required=True)
    p.add_argument("--subject", required=True, action="append")
    p.add_argument("--action", required=True, action="append")
    p.add_argument(
        "--method", choices=tuple(dict.fromkeys(METHODS + REAL_METHODS)), action="append"
    )
    p.add_argument(
        "--require",
        action="append",
        default=[],
        metavar="ACTION=LEVEL",
        help="Minimum action authentication: confirm, password or bio",
    )
    for name in ("client-rotate", "client-disable"):
        p = sub.add_parser(name)
        p.add_argument("--client", required=True, help="Client UUID or name")
    p = sub.add_parser("enrollment-create")
    p.add_argument("--subject", required=True)
    p = sub.add_parser("web-account-create", help="Enable Web login for an existing subject")
    p.add_argument("--subject", required=True)
    p.add_argument("--role", choices=("admin", "user"), default="user")
    p.add_argument("--password-file", type=Path)
    p = sub.add_parser(
        "web-password-reset", help="Reset a Web password and revoke browser sessions"
    )
    p.add_argument("--subject", required=True)
    p.add_argument("--password-file", type=Path)
    sub.add_parser("device-list")
    p = sub.add_parser("device-revoke")
    p.add_argument("--device-id", required=True, type=uuid.UUID)
    p = sub.add_parser("request-list")
    p.add_argument("--limit", type=int, default=50)
    p = sub.add_parser("audit-export")
    p.add_argument("--limit", type=int, default=1000)
    sub.add_parser("maintenance", help="Expire requests and remove stale rate-limit buckets")
    args = parser.parse_args()
    try:
        settings = Settings()
        if args.command == "keys-init":
            result = initialize_keys(settings)
        elif args.command == "keys-export":
            result = SigningKeys(settings).manifest()
        elif args.command == "migrate":
            migration = migrate_database(
                settings.database_url, timeout_seconds=settings.migration_timeout_seconds
            )
            result = {"schema": migration.current}
        elif args.command == "db-provision-runtime":
            from anyauth.server.provisioning import provision_runtime

            engine = make_engine(settings.database_url)
            with engine.begin() as connection:
                result = provision_runtime(
                    connection, args.role, args.password_file.read_text().strip()
                )
            engine.dispose()
        else:
            engine = make_engine(settings.database_url)
            with session_factory(engine).begin() as s:
                actor = getpass.getuser()
                match args.command:
                    case "check":
                        keys = SigningKeys(settings)
                        revisions = current_schema_versions(s.connection())
                        if revisions != (expected_schema_version(),):
                            raise ValueError("Database migration required")
                        result = {
                            "environment": settings.app_env,
                            "schema": revisions[0],
                            "signing_kid": keys.kid,
                            "mock_enabled": settings.enable_mock_authentication,
                        }
                    case "web-account-create" | "web-password-reset":
                        from anyauth.server.models import WebAccount
                        from anyauth.server.web.auth import create_account, replace_password

                        if args.password_file:
                            if settings.production and args.password_file.stat().st_mode & 0o077:
                                raise ValueError(
                                    "Web password file must have owner-only permissions"
                                )
                            password = args.password_file.read_text().rstrip("\r\n")
                        elif sys.stdin.isatty():
                            password = getpass.getpass("Web password (15–128 characters): ")
                            if password != getpass.getpass("Confirm password: "):
                                raise ValueError("Passwords do not match")
                        else:
                            raise ValueError("Provide --password-file for non-interactive use")
                        subject = find_subject(s, args.subject)
                        if args.command == "web-account-create":
                            account = create_account(s, subject, password, args.role)
                        else:
                            account = s.scalar(
                                select(WebAccount)
                                .where(WebAccount.subject_id == subject.id)
                                .with_for_update()
                            )
                            if not account:
                                raise ValueError("Web account not found")
                            replace_password(s, account, password, must_change=True)
                            service.audit(
                                s,
                                "web.password_reset",
                                "operator",
                                actor,
                                subject_id=str(subject.id),
                            )
                        result = {
                            "subject_id": str(subject.id),
                            "username": subject.username,
                            "role": account.role,
                        }
                    case "subject-create":
                        row = Subject(
                            username=args.username, display_name=args.display_name or args.username
                        )
                        s.add(row)
                        s.flush()
                        service.audit(
                            s, "subject.created", "operator", actor, subject_id=str(row.id)
                        )
                        result = {"subject_id": str(row.id), "username": row.username}
                    case "subject-disable":
                        row = find_subject(s, args.subject)
                        s.refresh(row, with_for_update=True)
                        row.enabled = False
                        service.audit(
                            s, "subject.disabled", "operator", actor, subject_id=str(row.id)
                        )
                        result = {"subject_id": str(row.id), "enabled": False}
                    case "client-create":
                        if any(not action or len(action) > 100 for action in args.action):
                            raise ValueError("Actions must contain 1..100 characters")
                        methods = args.method or list(REAL_METHODS)
                        if settings.production and any(
                            method not in REAL_METHODS for method in methods
                        ):
                            raise ValueError(
                                "Production supports confirmation, system credential and biometric methods only"
                            )
                        requirements = {}
                        for expression in args.require:
                            action, separator, level = expression.rpartition("=")
                            if not separator or action not in args.action or level not in LEVELS:
                                raise ValueError(
                                    "--require must be an allowed ACTION=confirm|password|bio"
                                )
                            requirements[action] = level
                        token = random_token()
                        row = AccessClient(
                            name=args.name,
                            token_hash=digest(token),
                            token_expires_at=db_now(s)
                            + timedelta(days=settings.client_token_ttl_days),
                            allowed_subjects=sorted(
                                {str(find_subject(s, ref).id) for ref in args.subject}
                            ),
                            allowed_actions=sorted(set(args.action)),
                            action_requirements=requirements,
                            allowed_methods=sorted(set(methods)),
                            allowed_assurances=["device_key"],
                        )
                        s.add(row)
                        s.flush()
                        service.audit(s, "client.created", "operator", actor, client_id=str(row.id))
                        result = {
                            "client_id": str(row.id),
                            "client_token": token,
                            "expires_at": row.token_expires_at.isoformat(),
                        }
                    case "client-rotate" | "client-disable":
                        row = s.scalar(
                            select(AccessClient)
                            .where(AccessClient.name == args.client)
                            .with_for_update()
                        )
                        if row is None:
                            try:
                                row = s.get(
                                    AccessClient, uuid.UUID(args.client), with_for_update=True
                                )
                            except ValueError:
                                pass
                        if row is None:
                            raise ValueError("Client not found")
                        if args.command == "client-rotate":
                            if not row.enabled:
                                raise ValueError("Client disabled")
                            token = random_token()
                            row.token_hash = digest(token)
                            row.token_expires_at = db_now(s) + timedelta(
                                days=settings.client_token_ttl_days
                            )
                            result = {
                                "client_id": str(row.id),
                                "client_token": token,
                                "expires_at": row.token_expires_at.isoformat(),
                            }
                        else:
                            row.enabled = False
                            result = {"client_id": str(row.id), "enabled": False}
                        service.audit(
                            s,
                            args.command.replace("-", "."),
                            "operator",
                            actor,
                            client_id=str(row.id),
                        )
                    case "enrollment-create":
                        result = create_enrollment(
                            s, find_subject(s, args.subject), settings.enrollment_ttl_seconds
                        )
                    case "device-list":
                        result = [
                            {
                                "device_id": str(d.id),
                                "subject_id": str(d.subject_id),
                                "name": d.name,
                                "platform": d.platform,
                                "enabled": d.enabled,
                                "token_expires_at": d.token_expires_at.isoformat()
                                if d.token_expires_at
                                else None,
                            }
                            for d in s.scalars(
                                select(Device).order_by(Device.created_at.desc()).limit(100)
                            )
                        ]
                    case "device-revoke":
                        row = s.get(Device, args.device_id, with_for_update=True)
                        if row is None:
                            raise ValueError("Device not found")
                        row.enabled, row.revoked_at = False, db_now(s)
                        for key in s.scalars(
                            select(DeviceKey).where(DeviceKey.device_id == row.id).with_for_update()
                        ):
                            key.enabled, key.revoked_at = False, row.revoked_at
                        service.audit(s, "device.revoked", "operator", actor, device_id=str(row.id))
                        result = {"device_id": str(row.id), "enabled": False}
                    case "request-list":
                        if not 1 <= args.limit <= 1000:
                            raise ValueError("Limit must be 1..1000")
                        result = [
                            {
                                "request_id": str(r.id),
                                "client_id": str(r.client_id),
                                "action": r.action,
                                "status": service.expire(s, r).status,
                                "assurance": r.required_assurance,
                            }
                            for r in s.scalars(
                                select(AuthorizationRequest)
                                .order_by(AuthorizationRequest.created_at.desc())
                                .limit(args.limit)
                            )
                        ]
                    case "audit-export":
                        if not 1 <= args.limit <= 10000:
                            raise ValueError("Limit must be 1..10000")
                        result = [
                            {
                                "id": str(r.id),
                                "event_type": r.event_type,
                                "actor_type": r.actor_type,
                                "actor_id": r.actor_id,
                                "request_id": str(r.request_id) if r.request_id else None,
                                "details": r.details,
                                "created_at": r.created_at.isoformat(),
                            }
                            for r in s.scalars(
                                select(AuditLog)
                                .order_by(AuditLog.created_at.desc())
                                .limit(args.limit)
                            )
                        ]
                    case "maintenance":
                        expired = s.execute(
                            update(AuthorizationRequest)
                            .where(
                                AuthorizationRequest.status.in_(["pending", "approved"]),
                                AuthorizationRequest.expires_at <= db_now(s),
                            )
                            .values(status="expired")
                        ).rowcount
                        deleted = s.execute(
                            delete(RateLimitBucket).where(
                                RateLimitBucket.window < int(db_now(s).timestamp()) // 60 - 10
                            )
                        ).rowcount
                        from anyauth.server.models import WebSession

                        s.execute(delete(WebSession).where(WebSession.expires_at <= db_now(s)))
                        service.audit(
                            s, "maintenance.completed", "operator", actor, expired=expired
                        )
                        result = {"expired_requests": expired, "removed_rate_buckets": deleted}
            engine.dispose()
        encoded = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
        if args.output:
            secure_write(args.output, encoded)
        else:
            sys.stdout.write(encoded)
    except (ValueError, ValidationError, OSError, SQLAlchemyError) as exc:
        # Never print SQL parameters, connection URLs, credential bodies or validation inputs.
        detail = (
            str(exc)
            if isinstance(exc, ValueError) and not isinstance(exc, ValidationError)
            else "Configuration, key file or storage operation failed"
        )
        parser.exit(1, detail + "\n")


if __name__ == "__main__":
    main()
