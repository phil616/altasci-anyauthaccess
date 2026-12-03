"""Browser account authorization and device ownership in the real production profile."""

import uuid
from datetime import timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from anyauth.protocol.crypto import digest
from anyauth.server.database import db_now
from anyauth.server.models import AccessClient, Subject, WebAccount, WebSession
from anyauth.server.web.auth import create_account
from tests.integration.test_production import ApprovalDevice, operation
from tests.integration.test_production import production as production

# Test credentials only; no default account or password exists in application startup.
ADMIN_PASSWORD = "test-only administrator password 4981"
USER_PASSWORD = "test-only personal password 6824"
NEW_PASSWORD = "a separate personal password 8374"


@pytest.fixture
def web(production):
    p = production
    with p.sessions.begin() as s:
        create_account(s, s.get(Subject, uuid.UUID(p.subject_id)), ADMIN_PASSWORD, "admin")
        subject = Subject(username="portal-user", display_name="林予安")
        s.add(subject)
        s.flush()
        create_account(s, subject, USER_PASSWORD)
        user_id = str(subject.id)
    admin = TestClient(p.app, base_url=p.sdk.url)
    user = TestClient(p.app, base_url=p.sdk.url)

    def login(client, username, password):
        result = client.post(
            "/web/api/auth/login",
            json={"username": username, "password": password},
            headers={"Origin": p.settings.web_origins[0], "X-AnyAuth-Request": "browser"},
        )
        assert result.status_code == 200, result.text
        return result.json()["csrf_token"]

    admin_csrf = login(admin, "operator", ADMIN_PASSWORD)
    user_csrf = login(user, "portal-user", USER_PASSWORD)

    def write(client, csrf, path, data=None, method="POST"):
        return client.request(
            method,
            "/web/api" + path,
            json=data or {},
            headers={
                "Origin": p.settings.web_origins[0],
                "X-AnyAuth-Request": "browser",
                "X-CSRF-Token": csrf,
            },
        )

    yield SimpleNamespace(
        p=p,
        admin=admin,
        user=user,
        admin_csrf=admin_csrf,
        user_csrf=user_csrf,
        write=write,
        login=login,
        user_id=user_id,
    )
    admin.close()
    user.close()


def test_backend_does_not_serve_frontend_and_uses_api_csp(web):
    for path in [
        "/",
        "/login",
        "/devices",
        "/requests",
        "/security",
        "/users",
        "/applications",
        "/audit",
        "/assets/index.js",
    ]:
        response = web.user.get(path)
        assert response.status_code == 404
        assert (
            response.headers["content-security-policy"]
            == "default-src 'none'; frame-ancestors 'none'"
        )
        assert response.headers["x-frame-options"] == "DENY"


def test_production_cookie_and_session_are_opaque_and_revocable(web):
    cookie = next(c for c in web.user.cookies.jar if c.name == "__Host-anyauth_session")
    assert cookie.secure and cookie.path == "/"
    assert not cookie.domain_specified
    assert cookie._rest.get("SameSite") == "strict"
    assert "HttpOnly" in cookie._rest
    with web.p.sessions() as s:
        row = s.scalar(select(WebSession).where(WebSession.token_hash == digest(cookie.value)))
        assert row and row.token_hash != cookie.value
        assert "password_hash" not in str(web.user.get("/web/api/auth/me").json())
    assert web.write(web.user, web.user_csrf, "/auth/logout").status_code == 200
    assert web.user.get("/web/api/auth/me").status_code == 401


def test_cross_origin_preflight_is_explicit_and_does_not_depend_on_database(web, monkeypatch):
    from anyauth.server.security import RateLimiter

    def offline(*args, **kwargs):
        raise RuntimeError("test storage offline")

    monkeypatch.setattr(RateLimiter, "allow", offline)
    origin = web.p.settings.web_origins[0]
    headers = {
        "Origin": origin,
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type,x-anyauth-request,x-csrf-token",
    }
    response = web.user.options("/web/api/auth/login", headers=headers)
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin
    assert response.headers["access-control-allow-credentials"] == "true"
    assert "Origin" in response.headers["vary"]
    assert response.headers["access-control-max-age"] == "600"
    for untrusted in [
        "https://evil.example.test",
        "https://console.example.test.evil.test",
        "null",
        web.p.sdk.url,
    ]:
        denied = web.user.options("/web/api/auth/login", headers=headers | {"Origin": untrusted})
        assert denied.status_code == 400
        assert "access-control-allow-origin" not in denied.headers
    denied = web.user.options(
        "/web/api/auth/login", headers=headers | {"Access-Control-Request-Headers": "authorization"}
    )
    assert denied.status_code == 400


def test_cross_origin_login_session_and_csrf_still_apply(web):
    origin = web.p.settings.web_origins[0]
    response = web.user.get("/web/api/auth/me", headers={"Origin": origin})
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin
    assert response.headers["access-control-allow-credentials"] == "true"
    assert "X-Request-ID" in response.headers["access-control-expose-headers"]
    for untrusted in ["https://evil.example.test", web.p.sdk.url, "null"]:
        denied = web.user.post(
            "/web/api/auth/logout",
            json={},
            headers={
                "Origin": untrusted,
                "X-AnyAuth-Request": "browser",
                "X-CSRF-Token": web.user_csrf,
            },
        )
        assert denied.status_code == 403
        assert "access-control-allow-origin" not in denied.headers
    assert web.user.get("/web/api/auth/me").status_code == 200
    missing_csrf = web.user.post(
        "/web/api/auth/logout", json={}, headers={"Origin": origin, "X-AnyAuth-Request": "browser"}
    )
    assert missing_csrf.status_code == 403
    assert missing_csrf.headers["access-control-allow-origin"] == origin


def test_cors_is_present_on_api_errors_and_storage_failures(web, monkeypatch):
    from anyauth.server.security import RateLimiter

    origin = web.p.settings.web_origins[0]
    for path, status in [("/web/api/missing", 404), ("/api/v1/client", 401)]:
        response = web.user.get(path, headers={"Origin": origin})
        assert response.status_code == status
        assert response.headers["access-control-allow-origin"] == origin

    def offline(*args, **kwargs):
        raise RuntimeError("test storage offline")

    monkeypatch.setattr(RateLimiter, "allow", offline)
    response = web.user.get("/web/api/auth/me", headers={"Origin": origin})
    assert response.status_code == 503
    assert response.headers["access-control-allow-origin"] == origin


def test_cors_is_present_on_unhandled_server_errors(web):
    app = web.p.http.app

    @app.get("/web/api/test-error")
    def fail():
        raise RuntimeError("intentional test exception")

    with TestClient(app, base_url=web.p.sdk.url, raise_server_exceptions=False) as client:
        origin = web.p.settings.web_origins[0]
        response = client.get("/web/api/test-error", headers={"Origin": origin})
        assert response.status_code == 500
        assert response.headers["access-control-allow-origin"] == origin
        assert response.headers["access-control-allow-credentials"] == "true"
        assert "Origin" in response.headers["vary"]


def test_web_login_and_session_over_http_backend(web):
    # The browser uses HTTPS; the reverse proxy forwards its cookie over HTTP.
    backend = "http://auth.example.test/web/api"
    headers = {"Origin": web.p.settings.web_origins[0], "X-AnyAuth-Request": "browser"}
    response = web.p.http.post(
        backend + "/auth/login",
        headers=headers,
        json={"username": "portal-user", "password": USER_PASSWORD},
    )
    assert response.status_code == 200, response.text
    assert "Secure" in response.headers["set-cookie"]
    cookie = response.cookies.get("__Host-anyauth_session")
    headers["Cookie"] = "__Host-anyauth_session=" + cookie
    headers["X-CSRF-Token"] = response.json()["csrf_token"]
    assert web.p.http.get(backend + "/auth/me", headers=headers).status_code == 200
    assert web.p.http.post(backend + "/auth/logout", headers=headers, json={}).status_code == 200
    assert web.p.http.get(backend + "/auth/me", headers=headers).status_code == 401


@pytest.mark.parametrize("path", ["/users", "/applications", "/audit", "/user-options"])
def test_regular_user_cannot_call_administrator_endpoints(web, path):
    assert web.user.get("/web/api" + path).status_code == 403


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Origin": "https://evil.test", "X-AnyAuth-Request": "browser"},
        {
            "Origin": "https://console.example.test",
            "X-AnyAuth-Request": "browser",
            "X-CSRF-Token": "wrong",
        },
    ],
)
def test_mutations_require_origin_marker_and_session_bound_csrf(web, headers):
    response = web.user.post(
        "/web/api/enrollments", json={"password": USER_PASSWORD}, headers=headers
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "CSRF_REJECTED"


def test_personal_device_binding_cannot_target_another_user(web):
    response = web.write(
        web.user,
        web.user_csrf,
        "/enrollments",
        {"password": USER_PASSWORD, "subject_id": web.p.subject_id},
    )
    assert response.status_code == 403
    response = web.write(web.user, web.user_csrf, "/enrollments", {"password": USER_PASSWORD})
    assert response.status_code == 201
    data = response.json()
    assert data["subject_id"] == web.user_id
    assert data["trusted_keys"]["public_url"] == web.p.sdk.url
    device = ApprovalDevice(web.p.http, data["enrollment_token"], web.p.settings.server_issuer)
    listed = web.user.get("/web/api/devices").json()
    assert [d["id"] for d in listed["items"]] == [device.configuration["device_id"]]
    assert "device_token" not in str(listed)
    # A known foreign UUID never grants revocation permission.
    foreign = web.p.device.configuration["device_id"]
    assert (
        web.write(
            web.user, web.user_csrf, f"/devices/{foreign}/revoke", {"password": USER_PASSWORD}
        ).status_code
        == 404
    )
    assert (
        web.write(
            web.user,
            web.user_csrf,
            f"/devices/{device.configuration['device_id']}/revoke",
            {"password": USER_PASSWORD},
        ).status_code
        == 200
    )
    assert web.p.http.get("/api/v1/device/requests", headers=device.headers).status_code == 403
    assert (
        web.p.http.get("/api/v1/device/requests", headers=web.p.device.headers).status_code == 200
    )


def test_personal_request_history_does_not_leak_other_users_context(web):
    saved = operation(web.p, {"document_id": "PRIVATE-ADMIN-DOCUMENT"})
    assert web.user.get("/web/api/requests").json()["items"] == []
    assert web.user.get(f"/web/api/requests/{saved['request_id']}").status_code == 404
    response = web.admin.get(f"/web/api/requests/{saved['request_id']}")
    assert response.json()["context"] == {"document_id": "PRIVATE-ADMIN-DOCUMENT"}
    assert web.admin.get("/web/api/overview").json()["counts"]["pending"] == 1


def test_sensitive_operations_recheck_password(web):
    response = web.write(web.user, web.user_csrf, "/enrollments", {"password": "wrong password"})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "REAUTHENTICATION_FAILED"


def test_admin_can_create_user_but_cannot_assign_administrator_role(web):
    body = {
        "username": "new-user",
        "display_name": "新用户",
        "temporary_password": USER_PASSWORD,
        "password": ADMIN_PASSWORD,
    }
    response = web.write(web.admin, web.admin_csrf, "/users", body | {"role": "admin"})
    assert response.status_code == 422
    response = web.write(web.admin, web.admin_csrf, "/users", body)
    assert response.status_code == 201
    assert response.json()["role"] == "user"
    with TestClient(web.p.app, base_url=web.p.sdk.url) as client:
        csrf = web.login(client, "new-user", USER_PASSWORD)
        assert client.get("/web/api/auth/me").json()["user"]["must_change_password"] is True
        assert client.get("/web/api/devices").status_code == 403
        changed = web.write(
            client,
            csrf,
            "/auth/password",
            {"current_password": USER_PASSWORD, "new_password": NEW_PASSWORD},
        )
        assert changed.status_code == 200
        assert changed.json()["user"]["must_change_password"] is False
        assert client.get("/web/api/devices").status_code == 200


def test_password_change_rotates_cookie_and_revokes_other_sessions(web):
    old_cookie = web.user.cookies.get("__Host-anyauth_session")
    with TestClient(web.p.app, base_url=web.p.sdk.url) as other:
        web.login(other, "portal-user", USER_PASSWORD)
        response = web.write(
            web.user,
            web.user_csrf,
            "/auth/password",
            {"current_password": USER_PASSWORD, "new_password": NEW_PASSWORD},
        )
        assert response.status_code == 200
        assert web.user.cookies.get("__Host-anyauth_session") != old_cookie
        assert response.json()["csrf_token"] != web.user_csrf
        assert other.get("/web/api/auth/me").status_code == 401
        assert web.user.get("/web/api/auth/me").status_code == 200


def test_idle_or_expired_browser_sessions_fail_closed(web):
    with web.p.sessions.begin() as s:
        account = s.scalar(
            select(WebAccount).where(WebAccount.subject_id == uuid.UUID(web.user_id))
        )
        for session in s.scalars(select(WebSession).where(WebSession.account_id == account.id)):
            session.last_seen_at = db_now(s) - timedelta(minutes=31)
    assert web.user.get("/web/api/auth/me").status_code == 401


def test_disable_user_and_password_reset_revoke_web_sessions(web):
    response = web.write(
        web.admin,
        web.admin_csrf,
        f"/users/{web.user_id}/state",
        {"enabled": False, "password": ADMIN_PASSWORD},
    )
    assert response.status_code == 200
    assert web.user.get("/web/api/auth/me").status_code == 401
    assert web.admin.get("/web/api/auth/me").status_code == 200
    assert (
        web.write(
            web.admin,
            web.admin_csrf,
            f"/users/{web.user_id}/state",
            {"enabled": True, "password": ADMIN_PASSWORD},
        ).status_code
        == 200
    )
    web.login(web.user, "portal-user", USER_PASSWORD)
    assert (
        web.write(
            web.admin,
            web.admin_csrf,
            f"/users/{web.user_id}/password",
            {"temporary_password": NEW_PASSWORD, "password": ADMIN_PASSWORD},
        ).status_code
        == 200
    )
    assert web.user.get("/web/api/auth/me").status_code == 401


def test_web_login_is_rate_limited_and_failure_does_not_enumerate_users(web):
    with TestClient(web.p.app, base_url=web.p.sdk.url) as client:
        headers = {"Origin": web.p.settings.web_origins[0], "X-AnyAuth-Request": "browser"}
        messages = []
        for username in ["portal-user", "missing-user", "missing-user"]:
            response = client.post(
                "/web/api/auth/login",
                json={"username": username, "password": "incorrect"},
                headers=headers,
            )
            assert response.status_code == 401
            messages.append(response.json()["error"]["message"])
        assert len(set(messages)) == 1
        # Two fixture logins plus three failures have consumed this source's allowance.
        assert (
            client.post(
                "/web/api/auth/login",
                json={"username": "operator", "password": ADMIN_PASSWORD},
                headers=headers,
            ).status_code
            == 429
        )


def test_web_app_permissions_and_tokens_are_admin_only_and_shown_once(web):
    body = {
        "name": "portal-integration",
        "subject_ids": [web.user_id],
        "actions": ["documents.publish"],
        "password": ADMIN_PASSWORD,
    }
    response = web.write(web.admin, web.admin_csrf, "/applications", body)
    assert response.status_code == 201
    data = response.json()
    assert data["client_token"]
    assert all(
        "client_token" not in row for row in web.admin.get("/web/api/applications").json()["items"]
    )
    assert (
        web.write(
            web.user, web.user_csrf, "/applications", body | {"password": USER_PASSWORD}
        ).status_code
        == 403
    )
    response = web.write(
        web.admin,
        web.admin_csrf,
        f"/applications/{data['id']}/rotate",
        {"password": ADMIN_PASSWORD},
    )
    assert response.status_code == 200
    assert response.json()["client_token"] != data["client_token"]
    with web.p.sessions() as s:
        assert s.get(AccessClient, uuid.UUID(data["id"])).token_hash == digest(
            response.json()["client_token"]
        )
    assert (
        web.write(
            web.admin,
            web.admin_csrf,
            f"/users/{web.p.subject_id}/state",
            {"password": ADMIN_PASSWORD, "enabled": False},
        ).status_code
        == 403
    )


def test_password_reset_serializes_with_login_and_cannot_leave_an_old_password_session(
    web, monkeypatch
):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from sqlalchemy import text

    from anyauth.server.web import auth

    entered, release = threading.Event(), threading.Event()
    original = auth.verify_password

    def delayed(password, stored):
        if password == USER_PASSWORD:
            entered.set()
            assert release.wait(timeout=3)
        return original(password, stored)

    monkeypatch.setattr(auth, "verify_password", delayed)
    with (
        TestClient(web.p.app, base_url=web.p.sdk.url) as other,
        ThreadPoolExecutor(max_workers=2) as executor,
    ):

        def login():
            return other.post(
                "/web/api/auth/login",
                json={"username": "portal-user", "password": USER_PASSWORD},
                headers={"Origin": web.p.settings.web_origins[0], "X-AnyAuth-Request": "browser"},
            )

        pending_login = executor.submit(login)
        assert entered.wait(timeout=2)
        pending_reset = executor.submit(
            web.write,
            web.admin,
            web.admin_csrf,
            f"/users/{web.user_id}/password",
            {"password": ADMIN_PASSWORD, "temporary_password": NEW_PASSWORD},
        )
        try:
            # The reset must wait for the login's account lock, then revoke its new session.
            for _ in range(100):
                with web.p.sessions() as s:
                    blocked = s.scalar(
                        text(
                            "SELECT EXISTS(SELECT 1 FROM pg_stat_activity WHERE wait_event_type='Lock' AND query LIKE '%web_accounts%')"
                        )
                    )
                if blocked:
                    break
                if pending_reset.done():
                    break
                threading.Event().wait(0.01)
            assert blocked, "Password reset must serialize with an in-flight password verification"
        finally:
            release.set()
        assert pending_login.result(timeout=5).status_code == 200
        assert pending_reset.result(timeout=5).status_code == 200
        assert other.get("/web/api/auth/me").status_code == 401
