"""Password hashing, opaque host-only sessions and explicit browser-origin protection."""

import base64
import hashlib
import hmac
import secrets
import threading
from datetime import timedelta

from sqlalchemy import delete

from anyauth.protocol.crypto import digest, random_token
from anyauth.server.database import db_now
from anyauth.server.errors import APIError, require
from anyauth.server.models import WebAccount, WebSession
from anyauth.server.services.audit import audit

# OWASP scrypt profile: N=2^15, r=8, p=3. Bound concurrent KDF memory per worker.
_KDF_SLOTS = threading.BoundedSemaphore(2)


def hash_password(password):
    if not isinstance(password, str) or not 15 <= len(password) <= 128:
        raise ValueError("密码须为 15–128 个字符，可使用空格和中文")
    salt = secrets.token_bytes(16)
    if not _KDF_SLOTS.acquire(blocking=False):
        raise APIError("AUTH_BUSY", "登录服务繁忙，请稍后重试", 503)
    try:
        value = hashlib.scrypt(password.encode(), salt=salt, n=32768, r=8, p=3, maxmem=67108864)
    finally:
        _KDF_SLOTS.release()
    return (
        "scrypt$32768$8$3$"
        + base64.b64encode(salt).decode()
        + "$"
        + base64.b64encode(value).decode()
    )


def verify_password(password, stored):
    if not isinstance(password, str) or len(password) > 128:
        return False
    try:
        algorithm, n, r, p, salt, expected = stored.split("$")
        if (algorithm, n, r, p) != ("scrypt", "32768", "8", "3"):
            return False
        if not _KDF_SLOTS.acquire(blocking=False):
            raise APIError("AUTH_BUSY", "登录服务繁忙，请稍后重试", 503)
        try:
            value = hashlib.scrypt(
                password.encode(),
                salt=base64.b64decode(salt, validate=True),
                n=32768,
                r=8,
                p=3,
                maxmem=67108864,
            )
        finally:
            _KDF_SLOTS.release()
        return hmac.compare_digest(value, base64.b64decode(expected, validate=True))
    except (ValueError, TypeError):
        return False


DUMMY_HASH = hash_password(random_token())


def cookie_name(settings):
    return "__Host-anyauth_session" if settings.production else "anyauth_session"


def csrf_token(token):
    return (
        base64.urlsafe_b64encode(hmac.digest(token.encode(), b"anyauth.web.csrf.v1", "sha256"))
        .decode()
        .rstrip("=")
    )


def protect_origin(request, settings):
    require(
        request.headers.get("origin") in settings.web_origins,
        "CSRF_REJECTED",
        "请从已配置的管理平台提交操作",
        403,
    )
    require(
        request.headers.get("x-anyauth-request") == "browser",
        "CSRF_REJECTED",
        "缺少浏览器请求标记",
        403,
    )
    require(
        request.headers.get("content-type", "").split(";")[0] == "application/json",
        "INVALID_REQUEST",
        "请使用 JSON 请求",
        415,
    )


def protect_csrf(request, token):
    supplied = request.headers.get("x-csrf-token", "")
    require(
        supplied.isascii() and hmac.compare_digest(supplied, csrf_token(token)),
        "CSRF_REJECTED",
        "页面会话已更新，请刷新后重试",
        403,
    )


def new_session(s, account, request, settings, response):
    token, now = random_token(), db_now(s)
    record = WebSession(
        account_id=account.id,
        token_hash=digest(token),
        user_agent=request.headers.get("user-agent", "")[:200],
        last_seen_at=now,
        expires_at=now + timedelta(hours=settings.web_session_hours),
    )
    s.add(record)
    response.set_cookie(
        cookie_name(settings),
        token,
        max_age=settings.web_session_hours * 3600,
        secure=settings.production,
        httponly=True,
        samesite="strict",
        path="/",
    )
    return token


def create_account(s, subject, password, role="user", must_change=False, actor="operator"):
    if role not in ("admin", "user"):
        raise ValueError("Invalid Web role")
    row = WebAccount(
        subject_id=subject.id,
        role=role,
        password_hash=hash_password(password),
        must_change_password=must_change,
    )
    s.add(row)
    s.flush()
    audit(
        s,
        "web.account_created",
        "operator" if actor == "operator" else "user",
        actor,
        subject_id=str(subject.id),
        role=role,
    )
    return row


def replace_password(s, account, password, *, must_change=False):
    account.password_hash = hash_password(password)
    account.must_change_password = must_change
    account.password_changed_at = db_now(s)
    s.execute(delete(WebSession).where(WebSession.account_id == account.id))
