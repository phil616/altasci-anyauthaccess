"""Real browser and real HTTP console workflow. Uses a temporary database schema."""

import json
import os
import re
import socket
import ssl
import subprocess
import sys
import threading
import time
import uuid
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest

from anyauth.server.models import Subject
from tests.integration.test_production import production as production
from tests.integration.test_web import ADMIN_PASSWORD, NEW_PASSWORD, USER_PASSWORD
from tests.integration.test_web import web as web


def test_web_console_browser_workflow_and_responsive_layout(web, tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    p = web.p
    with p.sessions.begin() as s:
        s.get(Subject, uuid.UUID(p.subject_id)).display_name = "周亦宁"
    for title, decision in [
        ("发布项目技术文档", "approve"),
        ("更新接口访问策略", "deny"),
        ("发布工作空间指南", None),
    ]:
        saved = p.sdk.create(
            p.subject_id,
            "documents.publish",
            title=title,
            context={"document_id": uuid.uuid4().hex, "revision": 7},
        )
        if decision:
            assert p.device.decide(saved, decision).status_code == 200
            if decision == "approve":
                p.sdk.consume(saved)
    with socket.socket() as api_socket, socket.socket() as frontend_socket:
        api_socket.bind(("127.0.0.1", 0))
        frontend_socket.bind(("127.0.0.1", 0))
        api_port = api_socket.getsockname()[1]
        frontend_port = frontend_socket.getsockname()[1]
    api_origin = f"https://anyauth-api.example.test:{api_port}"
    origin = f"https://anyauth.example.test:{frontend_port}"
    certificate, private_key = tmp_path / "tls.crt", tmp_path / "tls.key"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "ec",
            "-pkeyopt",
            "ec_paramgen_curve:P-256",
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=anyauth.example.test",
            "-addext",
            "subjectAltName=DNS:anyauth.example.test,DNS:anyauth-api.example.test,IP:127.0.0.1",
            "-keyout",
            str(private_key),
            "-out",
            str(certificate),
        ],
        check=True,
        capture_output=True,
    )
    frontend_dist = tmp_path / "frontend"
    subprocess.run(
        [
            "node",
            "node_modules/vite/bin/vite.js",
            "build",
            "--outDir",
            str(frontend_dist),
        ],
        cwd=Path("web/console"),
        env={**os.environ, "VITE_API_BASE_URL": api_origin},
        check=True,
        capture_output=True,
    )

    class Frontend(SimpleHTTPRequestHandler):
        def do_GET(self):
            if not Path(self.translate_path(self.path)).is_file() and not self.path.startswith(
                "/assets/"
            ):
                self.path = "/index.html"
            super().do_GET()

        def end_headers(self):
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src "
                + api_origin
                + "; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
            )
            self.send_header("Cache-Control", "no-store")
            super().end_headers()

        def log_message(self, *args):
            pass

    frontend_server = ThreadingHTTPServer(
        ("127.0.0.1", frontend_port), partial(Frontend, directory=str(frontend_dist))
    )
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(certificate, private_key)
    frontend_server.socket = tls.wrap_socket(frontend_server.socket, server_side=True)
    frontend_thread = threading.Thread(target=frontend_server.serve_forever, daemon=True)
    frontend_thread.start()
    environment = {
        **os.environ,
        "APP_ENV": "production",
        "ENABLE_MOCK_AUTHENTICATION": "false",
        "DATABASE_URL": p.settings.database_url,
        "SERVER_ISSUER": p.settings.server_issuer,
        "SERVER_PRIVATE_KEY": str(p.settings.server_private_key),
        "SERVER_PUBLIC_KEY": str(p.settings.server_public_key),
        "PUBLIC_URL": api_origin,
        "WEB_ORIGINS": json.dumps([origin]),
        "ALLOWED_HOSTS": '["127.0.0.1","anyauth-api.example.test"]',
        "RATE_LIMIT_PER_MINUTE": "1000",
        "WEB_LOGIN_PER_MINUTE": "20",
    }
    artifacts = Path("test-results/web")
    artifacts.mkdir(parents=True, exist_ok=True)
    with (artifacts / "server.log").open("w") as log:
        server = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "anyauth.server.asgi:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(api_port),
                "--ssl-certfile",
                str(certificate),
                "--ssl-keyfile",
                str(private_key),
                "--no-access-log",
            ],
            env=environment,
            stdout=log,
            stderr=log,
        )
        try:
            for _ in range(100):
                try:
                    if (
                        httpx.get(
                            f"https://127.0.0.1:{api_port}/healthz",
                            timeout=0.5,
                            trust_env=False,
                            verify=False,
                        ).status_code
                        == 200
                    ):
                        break
                except httpx.HTTPError:
                    pass
                assert server.poll() is None, "Read test-results/web/server.log"
                time.sleep(0.1)
            else:
                pytest.fail("Browser test server did not start")
            with playwright.sync_playwright() as pw:
                browser = pw.chromium.launch(
                    headless=True,
                    args=[
                        "--host-resolver-rules=MAP anyauth.example.test 127.0.0.1, MAP anyauth-api.example.test 127.0.0.1",
                        "--no-proxy-server",
                    ],
                )
                try:
                    page = browser.new_page(
                        viewport={"width": 1440, "height": 1080},
                        device_scale_factor=1,
                        ignore_https_errors=True,
                    )
                    page.emulate_media(reduced_motion="reduce")
                    errors = []
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.goto(origin)
                    page.get_by_role("heading", name="AnyAuth 管理平台").wait_for()
                    page.screenshot(path=str(artifacts / "login-desktop.png"), full_page=True)
                    page.set_viewport_size({"width": 390, "height": 844})
                    assert page.evaluate(
                        "document.documentElement.scrollWidth <= window.innerWidth"
                    )
                    page.screenshot(path=str(artifacts / "login-mobile.png"), full_page=True)
                    page.set_viewport_size({"width": 1440, "height": 1080})
                    page.get_by_label(re.compile(r"^用户名(?:\s*\*)?$")).fill("operator")
                    page.get_by_label(re.compile(r"^账户密码(?:\s*\*)?$")).fill(ADMIN_PASSWORD)
                    page.get_by_role("button", name="登录", exact=True).click()
                    page.get_by_role("heading", name="你好，周亦宁").wait_for()
                    page.get_by_role("heading", name="最近审批记录").wait_for()
                    assert not page.context.cookies(origin)
                    cookie = next(
                        c
                        for c in page.context.cookies(api_origin)
                        if c["name"] == "__Host-anyauth_session"
                    )
                    assert (
                        cookie["secure"] and cookie["httpOnly"] and cookie["sameSite"] == "Strict"
                    )
                    assert cookie["domain"] == "anyauth-api.example.test"
                    assert page.evaluate("document.cookie") == ""
                    page.reload()
                    page.get_by_role("heading", name="最近审批记录").wait_for()
                    page.screenshot(path=str(artifacts / "overview-desktop.png"), full_page=True)
                    assert page.get_by_text("发布工作空间指南", exact=True).count() == 1
                    assert page.evaluate("localStorage.length === 0 && sessionStorage.length === 0")
                    page.get_by_role("button", name="绑定新设备", exact=True).click()
                    page.get_by_role("dialog").get_by_label("确认账户密码").fill(ADMIN_PASSWORD)
                    page.get_by_role("button", name="生成绑定信息").click()
                    page.get_by_role("heading", name="在 Android 上完成绑定").wait_for()
                    qr = page.get_by_role("img", name="Android 设备注册二维码")
                    assert qr.get_attribute("src").startswith("data:image/png;base64,")
                    assert qr.evaluate("image => image.complete && image.naturalWidth > 100")
                    with page.expect_download() as downloaded:
                        page.get_by_role("button", name="下载绑定信息").click()
                    bundle = json.loads(Path(downloaded.value.path()).read_text())
                    assert bundle["type"] == "anyauth.enrollment.v1"
                    assert bundle["server_url"] == api_origin
                    assert bundle["trusted_keys"]["public_url"] == bundle["server_url"]
                    assert "qr_code" not in bundle and "qr_error" not in bundle
                    assert page.get_by_text("一次性注册令牌", exact=False).count() >= 1
                    assert (
                        page.get_by_role("dialog").get_by_label("注册令牌", exact=True).count() == 1
                    )
                    page.get_by_role("button", name="完成", exact=True).click()
                    assert page.get_by_role("img", name="Android 设备注册二维码").count() == 0
                    page.get_by_role("link", name="用户管理", exact=True).click()
                    page.get_by_role("heading", name="用户管理", exact=True).wait_for()
                    page.get_by_role("button", name="创建用户", exact=True).click()
                    dialog = page.get_by_role("dialog")
                    dialog.get_by_label(re.compile(r"^用户名(?:\s*\*)?$")).fill("browser-user")
                    dialog.get_by_label(re.compile(r"^显示名称(?:\s*\*)?$")).fill("陈知远")
                    dialog.get_by_label(re.compile(r"^初始密码(?:\s*\*)?$")).fill(USER_PASSWORD)
                    dialog.get_by_label(re.compile(r"^你的管理员密码(?:\s*\*)?$")).fill(
                        ADMIN_PASSWORD
                    )
                    dialog.get_by_role("button", name="创建用户", exact=True).click()
                    page.get_by_text("陈知远", exact=True).wait_for()
                    page.screenshot(path=str(artifacts / "users-desktop.png"), full_page=True)
                    page.get_by_role("link", name="接入应用", exact=True).click()
                    page.get_by_role("button", name="接入新应用").click()
                    dialog = page.get_by_role("dialog")
                    dialog.get_by_label("应用名称").fill("团队知识库")
                    dialog.get_by_label("允许的操作标识").fill(
                        "documents.publish\ndocuments.archive"
                    )
                    dialog.get_by_role("combobox", name="最低认证等级").first.click()
                    page.get_by_role("option", name="生物级", exact=True).click()
                    dialog.locator("input[name=subject_ids]").first.check()
                    dialog.get_by_label("你的管理员密码").fill(ADMIN_PASSWORD)
                    dialog.get_by_role("button", name="创建应用", exact=True).click()
                    page.get_by_role("heading", name="安全保存应用凭据").wait_for()
                    # Never screenshot the modal containing a plaintext application credential.
                    page.get_by_role("button", name="完成", exact=True).click()
                    page.get_by_text("团队知识库", exact=True).wait_for()
                    applications = page.evaluate(
                        "async (url) => (await fetch(url, {credentials: 'include'})).json()",
                        api_origin + "/web/api/applications",
                    )["items"]
                    created = next(a for a in applications if a["name"] == "团队知识库")
                    assert created["action_requirements"]["documents.publish"] == "bio"
                    page.get_by_role("link", name="审批记录", exact=True).click()
                    page.get_by_role("combobox", name="状态").click()
                    page.get_by_role("option", name="待审批", exact=True).click()
                    page.get_by_text("发布工作空间指南", exact=True).wait_for()
                    page.get_by_role("button", name="详情", exact=True).first.click()
                    page.get_by_role("heading", name="审批请求详情").wait_for()
                    assert (
                        page.get_by_role("dialog").get_by_text("revision", exact=False).count() > 0
                    )
                    page.screenshot(path=str(artifacts / "request-detail.png"), full_page=True)
                    page.get_by_role("button", name="关闭", exact=True).click()
                    page.get_by_role("link", name="工作概览", exact=True).click()
                    page.get_by_role("heading", name="最近审批记录").wait_for()
                    page.set_viewport_size({"width": 390, "height": 844})
                    assert page.evaluate(
                        "document.documentElement.scrollWidth <= window.innerWidth"
                    )
                    page.wait_for_timeout(5200)
                    page.screenshot(path=str(artifacts / "overview-mobile.png"), full_page=True)
                    page.get_by_role("button", name="打开导航").click()
                    page.get_by_role("button", name="退出登录", exact=True).click()
                    page.get_by_role("heading", name="AnyAuth 管理平台").wait_for()
                    page.get_by_label(re.compile(r"^用户名(?:\s*\*)?$")).fill("browser-user")
                    page.get_by_label(re.compile(r"^账户密码(?:\s*\*)?$")).fill(USER_PASSWORD)
                    page.get_by_role("button", name="登录", exact=True).click()
                    page.get_by_role("heading", name="设置你的个人密码").wait_for()
                    page.get_by_label(re.compile(r"^当前初始密码(?:\s*\*)?$")).fill(USER_PASSWORD)
                    page.get_by_label(re.compile(r"^新的个人密码(?:\s*\*)?$")).fill(NEW_PASSWORD)
                    page.get_by_label(re.compile(r"^再次输入新密码(?:\s*\*)?$")).fill(NEW_PASSWORD)
                    page.get_by_role("button", name="保存并进入控制台").click()
                    page.get_by_role("heading", name="你好，陈知远").wait_for()
                    assert page.get_by_role("link", name="用户管理", exact=True).count() == 0
                    page.wait_for_timeout(5200)
                    page.screenshot(path=str(artifacts / "personal-mobile.png"), full_page=True)
                    assert not errors, errors
                finally:
                    browser.close()
        finally:
            server.terminate()
            server.wait(timeout=10)
            frontend_server.shutdown()
            frontend_server.server_close()
            frontend_thread.join(timeout=5)
