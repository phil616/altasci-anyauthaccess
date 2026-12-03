"""API for the independently hosted Web console. Authorization is enforced here."""

import re
from datetime import timedelta
from types import SimpleNamespace
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import and_, case, delete, func, or_, select

from anyauth.protocol.crypto import digest, random_token
from anyauth.protocol.levels import REAL_METHODS
from anyauth.server import service
from anyauth.server.cli import create_enrollment
from anyauth.server.database import db_now
from anyauth.server.errors import require
from anyauth.server.models import (
    AccessClient,
    AuditLog,
    AuthorizationRequest,
    Device,
    DeviceKey,
    Subject,
    WebAccount,
    WebSession,
)
from anyauth.server.security import RateLimiter
from anyauth.server.web import auth
from anyauth.server.web.enrollment import enrollment_transfer
from anyauth.server.web.schemas import (
    Application,
    ChangePassword,
    CreateUser,
    Enroll,
    Login,
    OpenAccount,
    Reauthenticate,
    UserState,
)


def account_data(account, subject):
    return {
        "id": str(account.id),
        "subject_id": str(subject.id),
        "username": subject.username,
        "display_name": subject.display_name,
        "role": account.role,
        "must_change_password": account.must_change_password,
        "password_changed_at": account.password_changed_at.isoformat(),
    }


def effective_status(now):
    return case(
        (
            and_(
                AuthorizationRequest.status.in_(["pending", "approved"]),
                AuthorizationRequest.expires_at <= now,
            ),
            "expired",
        ),
        else_=AuthorizationRequest.status,
    )


def build_router(settings, db, sessions):
    router, limiter = APIRouter(), RateLimiter(sessions)

    def principal(request: Request, s=Depends(db, scope="function")):
        token = request.cookies.get(auth.cookie_name(settings), "")
        require(re.fullmatch(r"[A-Za-z0-9_-]{43}", token), "LOGIN_REQUIRED", "请登录后继续", 401)
        record = s.scalar(select(WebSession).where(WebSession.token_hash == digest(token)))
        require(record is not None, "LOGIN_REQUIRED", "登录已失效，请重新登录", 401)
        account = s.scalar(
            select(WebAccount)
            .where(WebAccount.id == record.account_id)
            .with_for_update(read=request.method in ("GET", "HEAD"))
        )
        # Re-read after the account lock: password reset may have revoked this session.
        record = s.scalar(
            select(WebSession)
            .where(WebSession.id == record.id)
            .execution_options(populate_existing=True)
        )
        now = db_now(s)
        require(
            record
            and record.expires_at > now
            and record.last_seen_at > now - timedelta(minutes=settings.web_idle_minutes),
            "LOGIN_REQUIRED",
            "登录已过期，请重新登录",
            401,
        )
        subject = service.check_subject(s, account.subject_id)
        request.state.actor_type, request.state.actor_id = "user", subject.id
        if request.method not in ("GET", "HEAD"):
            auth.protect_origin(request, settings)
            auth.protect_csrf(request, token)
        allowed = ("/web/api/auth/me", "/web/api/auth/logout", "/web/api/auth/password")
        require(
            not account.must_change_password or request.url.path in allowed,
            "PASSWORD_CHANGE_REQUIRED",
            "请先修改初始密码",
            403,
        )
        if record.last_seen_at < now - timedelta(seconds=60):
            record.last_seen_at = now
        return SimpleNamespace(
            account=account,
            subject=subject,
            session=record,
            token=token,
            admin=account.role == "admin",
        )

    def administrator(p=Depends(principal)):
        require(p.admin, "FORBIDDEN", "此操作需要管理员权限", 403)
        return p

    def reauthenticate(p, password):
        require(
            limiter.allow(digest(("web.reauthenticate:" + str(p.account.id)).encode()), 10),
            "RATE_LIMITED",
            "敏感操作尝试过于频繁，请稍后重试",
            429,
        )
        require(
            auth.verify_password(password, p.account.password_hash),
            "REAUTHENTICATION_FAILED",
            "账户密码不正确",
            403,
        )

    def subject_scope(p, column):
        return True if p.admin else column == p.subject.id

    def selected_subject(s, p, subject_id):
        require(
            subject_id is None or p.admin or subject_id == p.subject.id,
            "FORBIDDEN",
            "只能管理自己的认证设备",
            403,
        )
        return service.check_subject(s, subject_id or p.subject.id)

    def request_rows(s, p, *, status=None, page=1, limit=20):
        now = db_now(s)
        filters = [subject_scope(p, AuthorizationRequest.subject_id)]
        if status:
            filters.append(effective_status(now) == status)
        total = s.scalar(select(func.count()).select_from(AuthorizationRequest).where(*filters))
        rows = s.execute(
            select(AuthorizationRequest, AccessClient.name, Subject.display_name)
            .join(AccessClient, AuthorizationRequest.client_id == AccessClient.id)
            .join(Subject, AuthorizationRequest.subject_id == Subject.id)
            .where(*filters)
            .order_by(AuthorizationRequest.created_at.desc(), AuthorizationRequest.id)
            .offset((page - 1) * limit)
            .limit(limit)
        )
        return {
            "items": [
                {
                    "id": str(r.id),
                    "subject_id": str(r.subject_id),
                    "user": name,
                    "application": application,
                    "title": r.title,
                    "action": r.action,
                    "status": "expired"
                    if r.status in ("pending", "approved") and r.expires_at <= now
                    else r.status,
                    "created_at": r.created_at.isoformat(),
                    "expires_at": r.expires_at.isoformat(),
                    "method": r.required_method,
                    "required_level": r.required_level,
                    "assurance": r.required_assurance,
                }
                for r, application, name in rows
            ],
            "total": total,
            "page": page,
            "limit": limit,
        }

    @router.post("/web/api/auth/login")
    def login(body: Login, request: Request, response: Response, s=Depends(db, scope="function")):
        auth.protect_origin(request, settings)
        peer = request.client.host if request.client else "unknown"
        for value in ("web.login.ip:" + peer, "web.login.user:" + body.username.strip().casefold()):
            require(
                limiter.allow(digest(value.encode()), settings.web_login_per_minute),
                "RATE_LIMITED",
                "登录尝试过于频繁，请稍后重试",
                429,
            )
        row = s.execute(
            select(WebAccount, Subject)
            .join(Subject)
            .where(Subject.username == body.username.strip())
            .with_for_update(read=True, of=[WebAccount, Subject])
        ).first()
        valid = auth.verify_password(
            body.password, row[0].password_hash if row else auth.DUMMY_HASH
        )
        require(
            valid and row and row[1].enabled,
            "INVALID_LOGIN",
            "用户名或密码不正确，或账户不可用",
            401,
        )
        account, subject = row
        # Login always creates a fresh session; discard any earlier cookie session.
        previous = request.cookies.get(auth.cookie_name(settings), "")
        if previous and previous.isascii():
            s.execute(delete(WebSession).where(WebSession.token_hash == digest(previous)))
        token = auth.new_session(s, account, request, settings, response)
        service.audit(s, "web.login", "user", subject.id)
        return {"user": account_data(account, subject), "csrf_token": auth.csrf_token(token)}

    @router.get("/web/api/auth/me")
    def me(p=Depends(principal)):
        return {"user": account_data(p.account, p.subject), "csrf_token": auth.csrf_token(p.token)}

    @router.post("/web/api/auth/logout")
    def logout(response: Response, p=Depends(principal), s=Depends(db, scope="function")):
        s.delete(p.session)
        response.delete_cookie(
            auth.cookie_name(settings),
            path="/",
            secure=settings.production,
            httponly=True,
            samesite="strict",
        )
        service.audit(s, "web.logout", "user", p.subject.id)
        return {"ok": True}

    @router.post("/web/api/auth/password")
    def password(
        body: ChangePassword,
        request: Request,
        response: Response,
        p=Depends(principal),
        s=Depends(db, scope="function"),
    ):
        reauthenticate(p, body.current_password)
        require(
            body.current_password != body.new_password,
            "INVALID_PASSWORD",
            "新密码应与当前密码不同",
            400,
        )
        auth.replace_password(s, p.account, body.new_password)
        token = auth.new_session(s, p.account, request, settings, response)
        service.audit(s, "web.password_changed", "user", p.subject.id)
        return {"user": account_data(p.account, p.subject), "csrf_token": auth.csrf_token(token)}

    @router.get("/web/api/sessions")
    def list_sessions(p=Depends(principal), s=Depends(db, scope="function")):
        rows = s.scalars(
            select(WebSession)
            .where(WebSession.account_id == p.account.id, WebSession.expires_at > db_now(s))
            .order_by(WebSession.created_at.desc())
            .limit(50)
        )
        return {
            "idle_minutes": settings.web_idle_minutes,
            "items": [
                {
                    "current": row.id == p.session.id,
                    "user_agent": row.user_agent,
                    "created_at": row.created_at.isoformat(),
                    "last_seen_at": row.last_seen_at.isoformat(),
                    "expires_at": row.expires_at.isoformat(),
                }
                for row in rows
            ],
        }

    @router.post("/web/api/sessions/revoke-others")
    def revoke_sessions(
        body: Reauthenticate, p=Depends(principal), s=Depends(db, scope="function")
    ):
        reauthenticate(p, body.password)
        s.execute(
            delete(WebSession).where(
                WebSession.account_id == p.account.id, WebSession.id != p.session.id
            )
        )
        service.audit(s, "web.sessions_revoked", "user", p.subject.id)
        return {"ok": True}

    def available_approval_key():
        return (
            select(DeviceKey.id)
            .where(
                DeviceKey.device_id == Device.id,
                DeviceKey.enabled.is_(True),
                DeviceKey.revoked_at.is_(None),
                DeviceKey.capability == "approval",
                DeviceKey.assurance == "device_key",
            )
            .exists()
        )

    @router.get("/web/api/overview")
    def overview(p=Depends(principal), s=Depends(db, scope="function")):
        now = db_now(s)
        status_expression = effective_status(now)
        counts = dict(
            s.execute(
                select(status_expression, func.count())
                .where(subject_scope(p, AuthorizationRequest.subject_id))
                .group_by(status_expression)
            ).all()
        )
        active = s.scalar(
            select(func.count())
            .select_from(Device)
            .join(Subject)
            .where(
                subject_scope(p, Device.subject_id),
                Subject.enabled.is_(True),
                Device.platform == "android",
                available_approval_key(),
                Device.enabled.is_(True),
                Device.revoked_at.is_(None),
                Device.token_expires_at > now,
            )
        )
        users = (
            s.scalar(select(func.count()).select_from(Subject).where(Subject.enabled.is_(True)))
            if p.admin
            else None
        )
        return {
            "scope": "platform" if p.admin else "personal",
            "active_devices": active,
            "active_users": users,
            "counts": counts,
            "recent": request_rows(s, p, limit=6)["items"],
            "server_time": now.isoformat(),
            "environment": settings.app_env,
        }

    @router.get("/web/api/devices")
    def devices(
        page: int = Query(1, ge=1, le=500), p=Depends(principal), s=Depends(db, scope="function")
    ):
        condition = subject_scope(p, Device.subject_id)
        rows = s.execute(
            select(Device, Subject.display_name, Subject.enabled, available_approval_key())
            .join(Subject)
            .where(condition)
            .order_by(Device.created_at.desc(), Device.id)
            .offset((page - 1) * 20)
            .limit(20)
        )
        return {
            "items": [
                {
                    "id": str(d.id),
                    "name": d.name,
                    "subject_id": str(d.subject_id),
                    "user": name,
                    "platform": d.platform,
                    "account_enabled": user_enabled,
                    "signing_available": signable,
                    "authentication_levels": [
                        {
                            "capability": key.capability,
                            "attested": bool(key.attestation.get("verified")),
                        }
                        for key in s.scalars(
                            select(DeviceKey).where(
                                DeviceKey.device_id == d.id,
                                DeviceKey.enabled.is_(True),
                                DeviceKey.revoked_at.is_(None),
                            )
                        )
                    ],
                    "enabled": d.enabled and d.revoked_at is None,
                    "created_at": d.created_at.isoformat(),
                    "expires_at": d.token_expires_at.isoformat(),
                    "revoked_at": d.revoked_at.isoformat() if d.revoked_at else None,
                }
                for d, name, user_enabled, signable in rows
            ],
            "page": page,
            "limit": 20,
            "total": s.scalar(select(func.count()).select_from(Device).where(condition)),
        }

    @router.post("/web/api/enrollments", status_code=201)
    def enrollment(
        body: Enroll, request: Request, p=Depends(principal), s=Depends(db, scope="function")
    ):
        reauthenticate(p, body.password)
        subject = selected_subject(s, p, body.subject_id)
        result = create_enrollment(
            s,
            subject,
            ttl=settings.enrollment_ttl_seconds,
            actor_type="user",
            actor_id=p.subject.id,
        )
        origin = settings.public_url or str(request.base_url).rstrip("/")
        if body.emulator:
            require(
                not settings.production
                and request.url.scheme == "http"
                and request.url.hostname in ("localhost", "127.0.0.1"),
                "INVALID_REQUEST",
                "模拟器地址仅限本机开发环境",
                400,
            )
            port = request.url.port
            origin = "http://10.0.2.2" + (f":{port}" if port and port != 80 else "")

        manifest = request.app.state.signing_keys.manifest()
        manifest["public_url"] = origin
        service.audit(s, "web.enrollment_created", "user", p.subject.id, subject_id=str(subject.id))
        return enrollment_transfer(
            result, manifest, origin, settings.server_issuer, subject.username
        )

    @router.post("/web/api/devices/{device_id}/revoke")
    def revoke(
        device_id: UUID, body: Reauthenticate, p=Depends(principal), s=Depends(db, scope="function")
    ):
        reauthenticate(p, body.password)
        device = s.scalar(
            select(Device)
            .where(Device.id == device_id, subject_scope(p, Device.subject_id))
            .with_for_update()
        )
        require(device is not None, "NOT_FOUND", "设备不存在", 404)
        device.enabled, device.revoked_at = False, db_now(s)
        for key in s.scalars(
            select(DeviceKey).where(DeviceKey.device_id == device.id).with_for_update()
        ):
            key.enabled, key.revoked_at = False, db_now(s)
        service.audit(
            s,
            "web.device_revoked",
            "user",
            p.subject.id,
            device_id=str(device.id),
            subject_id=str(device.subject_id),
        )
        return {"ok": True}

    @router.get("/web/api/requests")
    def requests(
        status: str | None = None,
        page: int = Query(1, ge=1, le=500),
        p=Depends(principal),
        s=Depends(db, scope="function"),
    ):
        require(
            status is None
            or status in ("pending", "approved", "denied", "expired", "cancelled", "consumed"),
            "INVALID_REQUEST",
            "未知审批状态",
            400,
        )
        return request_rows(s, p, status=status, page=page)

    @router.get("/web/api/requests/{request_id}")
    def request_detail(request_id: UUID, p=Depends(principal), s=Depends(db, scope="function")):
        row = s.scalar(
            select(AuthorizationRequest).where(
                AuthorizationRequest.id == request_id,
                subject_scope(p, AuthorizationRequest.subject_id),
            )
        )
        require(row is not None, "NOT_FOUND", "请求不存在", 404)
        return {
            "id": str(row.id),
            "title": row.title,
            "action": row.action,
            "description": row.description,
            "required_level": row.required_level,
            "context": row.context,
            "binding_code": row.binding_code,
            "request_hash": row.request_hash,
            "status": "expired"
            if row.status in ("pending", "approved") and row.expires_at <= db_now(s)
            else row.status,
            "subject_id": str(row.subject_id),
            "application": s.get(AccessClient, row.client_id).name,
            "created_at": row.created_at.isoformat(),
            "expires_at": row.expires_at.isoformat(),
            "approved_at": row.approved_at.isoformat() if row.approved_at else None,
            "consumed_at": row.consumed_at.isoformat() if row.consumed_at else None,
        }

    @router.get("/web/api/users")
    def users(
        q: str = Query("", max_length=100),
        page: int = Query(1, ge=1, le=500),
        p=Depends(administrator),
        s=Depends(db, scope="function"),
    ):
        condition = or_(
            Subject.username.ilike("%" + q + "%"), Subject.display_name.ilike("%" + q + "%")
        )
        rows = s.execute(
            select(Subject, WebAccount)
            .outerjoin(WebAccount)
            .where(condition)
            .order_by(Subject.created_at.desc(), Subject.id)
            .offset((page - 1) * 20)
            .limit(20)
        )
        return {
            "items": [
                {
                    "id": str(user.id),
                    "username": user.username,
                    "display_name": user.display_name,
                    "enabled": user.enabled,
                    "role": account.role if account else None,
                    "must_change_password": account.must_change_password if account else False,
                    "created_at": user.created_at.isoformat(),
                    "device_count": s.scalar(
                        select(func.count())
                        .select_from(Device)
                        .where(
                            Device.subject_id == user.id,
                            Device.enabled.is_(True),
                            Device.revoked_at.is_(None),
                        )
                    ),
                }
                for user, account in rows
            ],
            "total": s.scalar(select(func.count()).select_from(Subject).where(condition)),
            "page": page,
            "limit": 20,
        }

    @router.get("/web/api/user-options")
    def user_options(p=Depends(administrator), s=Depends(db, scope="function")):
        rows = s.scalars(
            select(Subject).where(Subject.enabled.is_(True)).order_by(Subject.username).limit(1001)
        ).all()
        require(len(rows) <= 1000, "TOO_MANY_USERS", "用户较多，请使用运维工具配置应用权限", 409)
        return {
            "items": [
                {"id": str(r.id), "username": r.username, "display_name": r.display_name}
                for r in rows
            ]
        }

    @router.post("/web/api/users", status_code=201)
    def create_user(body: CreateUser, p=Depends(administrator), s=Depends(db, scope="function")):
        reauthenticate(p, body.password)
        user = Subject(username=body.username, display_name=body.display_name)
        s.add(user)
        s.flush()
        account = auth.create_account(
            s, user, body.temporary_password, must_change=True, actor=str(p.subject.id)
        )
        return {"id": str(user.id), "username": user.username, "role": account.role}

    @router.post("/web/api/users/{subject_id}/account", status_code=201)
    def open_account(
        subject_id: UUID,
        body: OpenAccount,
        p=Depends(administrator),
        s=Depends(db, scope="function"),
    ):
        reauthenticate(p, body.password)
        subject = service.check_subject(s, subject_id)
        auth.create_account(
            s, subject, body.temporary_password, must_change=True, actor=str(p.subject.id)
        )
        return {"ok": True}

    def managed_user(s, subject_id):
        account = s.scalar(
            select(WebAccount).where(WebAccount.subject_id == subject_id).with_for_update()
        )
        require(
            not account or account.role != "admin", "FORBIDDEN", "管理员账户由运维工具维护", 403
        )
        subject = s.get(Subject, subject_id, with_for_update=True)
        require(subject is not None, "NOT_FOUND", "用户不存在", 404)
        return subject, account

    @router.post("/web/api/users/{subject_id}/state")
    def user_state(
        subject_id: UUID, body: UserState, p=Depends(administrator), s=Depends(db, scope="function")
    ):
        reauthenticate(p, body.password)
        subject, account = managed_user(s, subject_id)
        subject.enabled = body.enabled
        if account and not body.enabled:
            s.execute(delete(WebSession).where(WebSession.account_id == account.id))
        service.audit(
            s,
            "web.user_enabled" if body.enabled else "web.user_disabled",
            "user",
            p.subject.id,
            subject_id=str(subject.id),
        )
        return {"ok": True}

    @router.post("/web/api/users/{subject_id}/password")
    def reset_user(
        subject_id: UUID,
        body: OpenAccount,
        p=Depends(administrator),
        s=Depends(db, scope="function"),
    ):
        reauthenticate(p, body.password)
        subject, account = managed_user(s, subject_id)
        require(account is not None, "NOT_FOUND", "该用户尚未开通网页登录", 404)
        auth.replace_password(s, account, body.temporary_password, must_change=True)
        service.audit(s, "web.password_reset", "user", p.subject.id, subject_id=str(subject.id))
        return {"ok": True}

    def application_data(row):
        return {
            "id": str(row.id),
            "name": row.name,
            "enabled": row.enabled,
            "subject_ids": row.allowed_subjects,
            "actions": row.allowed_actions,
            "action_requirements": row.action_requirements,
            "expires_at": row.token_expires_at.isoformat(),
            "created_at": row.created_at.isoformat(),
        }

    @router.get("/web/api/applications")
    def applications(
        page: int = Query(1, ge=1, le=500),
        p=Depends(administrator),
        s=Depends(db, scope="function"),
    ):
        rows = s.scalars(
            select(AccessClient)
            .order_by(AccessClient.created_at.desc())
            .offset((page - 1) * 20)
            .limit(20)
        )
        return {
            "items": [application_data(r) for r in rows],
            "page": page,
            "limit": 20,
            "total": s.scalar(select(func.count()).select_from(AccessClient)),
        }

    def application_permissions(s, body):
        actions = sorted({action.strip() for action in body.actions})
        require(
            all(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,99}", a) for a in actions),
            "INVALID_ACTION",
            "操作标识只能包含字母、数字、点、冒号、横线或下划线",
            400,
        )
        require(
            set(body.action_requirements) <= set(actions),
            "INVALID_ACTION",
            "等级策略只能配置已授权的操作",
            400,
        )
        ids = {str(value) for value in body.subject_ids}
        found = s.scalar(
            select(func.count())
            .select_from(Subject)
            .where(Subject.id.in_(body.subject_ids), Subject.enabled.is_(True))
        )
        require(found == len(ids), "INVALID_USER", "请选择有效用户", 400)
        return actions, sorted(ids)

    @router.post("/web/api/applications", status_code=201)
    def create_application(
        body: Application, p=Depends(administrator), s=Depends(db, scope="function")
    ):
        reauthenticate(p, body.password)
        actions, ids = application_permissions(s, body)
        token = random_token()
        row = AccessClient(
            name=body.name,
            token_hash=digest(token),
            allowed_subjects=ids,
            allowed_actions=actions,
            action_requirements=body.action_requirements,
            allowed_methods=list(REAL_METHODS),
            allowed_assurances=["device_key"],
            token_expires_at=db_now(s) + timedelta(days=settings.client_token_ttl_days),
        )
        s.add(row)
        s.flush()
        service.audit(s, "web.client_created", "user", p.subject.id, client_id=str(row.id))
        return {**application_data(row), "client_token": token}

    @router.put("/web/api/applications/{client_id}")
    def update_application(
        client_id: UUID,
        body: Application,
        p=Depends(administrator),
        s=Depends(db, scope="function"),
    ):
        reauthenticate(p, body.password)
        row = s.get(AccessClient, client_id, with_for_update=True)
        require(row is not None, "NOT_FOUND", "应用不存在", 404)
        actions, ids = application_permissions(s, body)
        row.name, row.allowed_actions, row.allowed_subjects = body.name, actions, ids
        row.action_requirements = body.action_requirements
        row.allowed_methods = list(REAL_METHODS)
        service.audit(s, "web.client_updated", "user", p.subject.id, client_id=str(row.id))
        return application_data(row)

    @router.post("/web/api/applications/{client_id}/{operation}")
    def application_action(
        client_id: UUID,
        operation: str,
        body: Reauthenticate,
        p=Depends(administrator),
        s=Depends(db, scope="function"),
    ):
        reauthenticate(p, body.password)
        require(operation in ("rotate", "disable"), "NOT_FOUND", "操作不存在", 404)
        row = s.get(AccessClient, client_id, with_for_update=True)
        require(row is not None, "NOT_FOUND", "应用不存在", 404)
        result = {}
        if operation == "rotate":
            require(row.enabled, "FORBIDDEN", "已停用的应用不能轮换凭据", 403)
            token = random_token()
            row.token_hash, row.token_expires_at = (
                digest(token),
                db_now(s) + timedelta(days=settings.client_token_ttl_days),
            )
            result["client_token"] = token
        else:
            row.enabled = False
        service.audit(s, "web.client_" + operation, "user", p.subject.id, client_id=str(row.id))
        return {**application_data(row), **result}

    @router.get("/web/api/audit")
    def audit(
        page: int = Query(1, ge=1, le=500),
        p=Depends(administrator),
        s=Depends(db, scope="function"),
    ):
        rows = s.scalars(
            select(AuditLog)
            .order_by(AuditLog.created_at.desc(), AuditLog.id)
            .offset((page - 1) * 20)
            .limit(20)
        )
        return {
            "items": [
                {
                    "id": str(r.id),
                    "event": r.event_type,
                    "actor_type": r.actor_type,
                    "actor_id": r.actor_id,
                    "request_id": str(r.request_id) if r.request_id else None,
                    "details": r.details,
                    "created_at": r.created_at.isoformat(),
                }
                for r in rows
            ],
            "page": page,
            "limit": 20,
            "total": s.scalar(select(func.count()).select_from(AuditLog)),
        }

    return router
