"""Node Web client against the actual Python service, signatures and PostgreSQL."""

import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

import httpx
import pytest

from anyauth.protocol.crypto import load_public, random_token, verify
from anyauth.server.cli import create_enrollment
from anyauth.server.models import AccessClient, Subject
from tests.integration.test_production import ApprovalDevice
from tests.integration.test_production import production as production

NODE_CLIENT = Path("examples/node-web-client").resolve()


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def stop(process):
    if process.poll() is None:
        process.terminate()
        process.wait(timeout=20)


def wait_ready(url, process):
    for _ in range(100):
        assert process.poll() is None, "Read the isolated node-client test process logs"
        try:
            if httpx.get(url + "/healthz", trust_env=False, timeout=0.3).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.1)
    pytest.fail("Node client test process startup timed out")


@pytest.mark.skipif(
    not shutil.which("node") or not (NODE_CLIENT / "node_modules/express").exists(),
    reason="Node 24.14+ and npm ci in examples/node-web-client are required",
)
@pytest.mark.parametrize("password_mode", [False, True])
def test_node_web_client_real_service_approval_denial_cancellation_and_restart(
    production, tmp_path, password_mode
):
    pw_api = pytest.importorskip("playwright.sync_api")
    p = production
    with p.sessions.begin() as session:
        second = Subject(username="secondary", display_name="Second user")
        session.add(second)
        session.flush()
        second_id = str(second.id)
        app_client = session.get(AccessClient, uuid.UUID(p.client_id))
        app_client.allowed_actions = [
            "documents.publish",
            "note.delete" if password_mode else "notes.delete",
        ]
        app_client.allowed_subjects = [p.subject_id, second_id]
        registration = create_enrollment(session, second)
    second_device = ApprovalDevice(
        p.http, registration["enrollment_token"], p.settings.server_issuer
    )
    auth_origin, node_origin = f"http://127.0.0.1:{free_port()}", f"http://127.0.0.1:{free_port()}"
    password = random_token()
    node_environment = {
        **os.environ,
        "ANYAUTH_URL": auth_origin,
        "ANYAUTH_CLIENT_ID": p.client_id,
        "ANYAUTH_CLIENT_TOKEN": p.token,
        "ANYAUTH_CLIENT_FILE": "",
        "ANYAUTH_TRUSTED_KEYS_FILE": "",
        "ANYAUTH_SUBJECT_ID": "",
        "ANYAUTH_ALLOW_INSECURE": "true",
        "PUBLIC_ORIGIN": node_origin,
        "PORT": node_origin.rsplit(":", 1)[1],
        "HOST": "127.0.0.1",
        "WEB_PASSWORD": password if password_mode else "",
        "WEB_PASSWORD_FILE": "",
        "DATA_DIR": str(tmp_path / "node-data"),
    }
    # Production policy, actual HTTP transport; only this local test uses HTTP origins.
    auth_environment = {
        **os.environ,
        "APP_ENV": "production",
        "DATABASE_URL": p.settings.database_url,
        "PUBLIC_URL": p.settings.public_url,
        "WEB_ORIGINS": json.dumps(p.settings.web_origins),
        "ALLOWED_HOSTS": '["auth.example.test","127.0.0.1"]',
        "SERVER_ISSUER": p.settings.server_issuer,
        "SERVER_PRIVATE_KEY": str(p.settings.server_private_key),
        "SERVER_PUBLIC_KEY": str(p.settings.server_public_key),
        "ENABLE_MOCK_AUTHENTICATION": "false",
        "RATE_LIMIT_PER_MINUTE": "1000",
    }
    with ExitStack() as stack:
        auth_log = stack.enter_context((tmp_path / "auth-server.log").open("w"))
        auth = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "anyauth.server.asgi:app",
                "--host",
                "127.0.0.1",
                "--port",
                auth_origin.rsplit(":", 1)[1],
                "--no-access-log",
            ],
            env=auth_environment,
            stdout=auth_log,
            stderr=auth_log,
        )
        stack.callback(stop, auth)
        wait_ready(auth_origin, auth)

        def start_node():
            log = stack.enter_context((tmp_path / "node-server.log").open("a"))
            process = subprocess.Popen(
                ["node", "src/server.js"],
                cwd=NODE_CLIENT,
                env=node_environment,
                stdout=log,
                stderr=log,
            )
            stack.callback(stop, process)
            wait_ready(node_origin, process)
            return process

        node = start_node()

        def decide(operation, decision, authenticator=p.device):
            with httpx.Client(base_url=auth_origin, trust_env=False) as device:
                pending = device.get("/api/v1/device/requests", headers=authenticator.headers)
                pending.raise_for_status()
                saved = next(
                    item
                    for item in pending.json()["requests"]
                    if item["request_id"] == operation["request_id"]
                )
                saved["signed_payload"] = verify(
                    saved["request_jws"],
                    load_public(p.settings.server_public_key.read_text()),
                    "3a.request.v1",
                    issuer=p.settings.server_issuer,
                )
                response = device.post(
                    f"/api/v1/device/requests/{operation['request_id']}/proof",
                    json=authenticator.proof(saved, decision),
                    headers=authenticator.headers,
                )
                assert response.status_code == 200, response.text

        with pw_api.sync_playwright() as pw, ExitStack() as browser_stack:
            browser = pw.chromium.launch(headless=True)
            browser_stack.callback(browser.close)
            context = browser.new_context(viewport={"width": 1360, "height": 1000})
            browser_stack.callback(context.close)
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(node_origin)
            if password_mode:
                page.get_by_label("访问密码").fill(password)
                page.get_by_role("button", name="进入工作台", exact=True).click()
            page.get_by_role("heading", name="新建笔记").wait_for()
            page.get_by_role("combobox", name="审批用户").click()
            assert page.get_by_role("option").count() == 2
            page.get_by_role("option", name="Operator (@operator)").click()
            page.get_by_label(re.compile(r"^标题")).fill("真实审批后删除的笔记")
            page.get_by_label("内容").fill("Node 写入 SQLite，不伪造删除结果。")
            page.get_by_role("button", name="保存笔记", exact=True).click()
            page.get_by_role("heading", name="真实审批后删除的笔记", exact=True).wait_for()
            with page.expect_response(
                lambda response: response.url.endswith("/delete-request")
            ) as r:
                page.get_by_role("button", name="请求删除", exact=True).click()
            operation = r.value.json()
            assert r.value.status == 201, operation
            assert page.locator(".binding").inner_text() == operation["binding_code"]
            csrf = context.request.get(node_origin + "/api/session").json()["csrf"]
            headers = {
                "Origin": node_origin,
                "X-Example-Request": "browser",
                "X-CSRF-Token": csrf,
            }

            def call(path, data=None, method="POST"):
                return context.request.fetch(
                    node_origin + "/api" + path, method=method, data=data or {}, headers=headers
                )

            assert call(f"/operations/{operation['id']}/execute").status == 409
            assert len(context.request.get(node_origin + "/api/notes").json()["items"]) == 1
            decide(operation, "approve")
            page.get_by_role("button", name="验证授权并删除", exact=True).wait_for(timeout=15000)
            page.get_by_role("button", name="验证授权并删除", exact=True).click()
            page.get_by_text("授权验证通过 · 已删除", exact=True).wait_for()
            assert context.request.get(node_origin + "/api/notes").json()["items"] == []
            assert call(f"/operations/{operation['id']}/execute").status == 200

            def request_note(title, subject_id=p.subject_id):
                note = call("/notes", {"title": title, "body": "持久化测试内容"}).json()
                result = call(f"/notes/{note['id']}/delete-request", {"subject_id": subject_id})
                assert result.status == 201, result.text()
                return note, result.json()

            denied_note, denied = request_note("拒绝后保留")
            decide(denied, "deny")
            assert (
                context.request.get(node_origin + f"/api/operations/{denied['id']}").json()[
                    "status"
                ]
                == "denied"
            )
            assert call(f"/operations/{denied['id']}/execute").status == 409
            cancelled_note, cancelled = request_note("取消后保留")
            assert call(f"/operations/{cancelled['id']}/cancel").status == 200

            _, concurrent = request_note("并发只执行一次", second_id)
            decide(concurrent, "approve", second_device)
            cookies = {cookie["name"]: cookie["value"] for cookie in context.cookies()}

            def execute(_):
                return httpx.post(
                    node_origin + f"/api/operations/{concurrent['id']}/execute",
                    json={},
                    headers=headers,
                    cookies=cookies,
                    trust_env=False,
                    timeout=15,
                ).status_code

            with ThreadPoolExecutor(max_workers=5) as pool:
                codes = list(pool.map(execute, range(5)))
            assert 200 in codes and set(codes) <= {200, 409}
            with sqlite3.connect(tmp_path / "node-data/business.sqlite3") as db:
                assert db.execute("SELECT COUNT(*) FROM grant_uses").fetchone()[0] == 2
                assert db.execute("SELECT COUNT(*) FROM notes").fetchone()[0] == 2

            assert (
                context.request.post(node_origin + "/api/notes", data={"title": "CSRF"}).status
                == 403
            )
            with httpx.Client(base_url=node_origin, trust_env=False) as foreign:
                if password_mode:
                    login = foreign.post("/api/login", json={"password": password}, headers=headers)
                    assert login.status_code == 200
                else:
                    assert foreign.get("/api/session").json()["authenticated"] is True
                assert foreign.get(f"/api/operations/{operation['id']}").status_code == 404

            stop(node)
            node = start_node()
            assert call(f"/operations/{operation['id']}/execute").status == 200
            notes = context.request.get(node_origin + "/api/notes").json()["items"]
            assert {note["id"] for note in notes} == {denied_note["id"], cancelled_note["id"]}
            page.reload()
            page.get_by_role("heading", name="新建笔记").wait_for()
            artifacts = Path("test-results/node-web")
            artifacts.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(artifacts / "desktop.png"), full_page=True)
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.screenshot(path=str(artifacts / "mobile.png"), full_page=True)
            assert not errors
