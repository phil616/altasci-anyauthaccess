"""Go binary against AnyAuth, PostgreSQL, device signatures and an HTTP upstream."""

import json
import shutil
import socket
import ssl
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread
from types import SimpleNamespace
from uuid import UUID

import httpx
import pytest

from anyauth.server.models import AccessClient
from tests.integration.test_production import production as production

pytestmark = pytest.mark.skipif(
    not shutil.which("go") or not shutil.which("openssl"), reason="Go and OpenSSL required"
)


@pytest.fixture(scope="module")
def binary(tmp_path_factory):
    path = tmp_path_factory.mktemp("protector") / "upstream-protector"
    subprocess.run(["go", "build", "-o", path, "."], cwd="examples/upstream-protector", check=True)
    return path


@contextmanager
def serving(handler, tls=None):
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        if tls:
            server.socket = tls.wrap_socket(server.socket, server_side=True)
        thread = Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        try:
            yield f"{'https' if tls else 'http'}://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


@pytest.fixture
def web(production, tmp_path, binary, request):
    p = production
    calls = []
    w = SimpleNamespace(p=p, calls=calls, slow=Event(), release=Event(), tamper=False)
    with p.sessions.begin() as session:
        session.get(AccessClient, UUID(p.client_id)).allowed_actions = ["session.login"]

    class Echo(BaseHTTPRequestHandler):
        def do_GET(self):
            calls.append(
                (
                    self.path,
                    self.headers,
                    self.rfile.read(int(self.headers.get("Content-Length", 0))),
                )
            )
            if self.path == "/slow":
                w.slow.set()
                w.release.wait(5)
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Set-Cookie", "app=1")
            self.send_header("Set-Cookie", "other=2")
            self.send_header("Set-Cookie", "anyauth_access=bad")
            self.end_headers()
            self.wfile.write(b"protected content")

        do_POST = do_GET

    # Bridge TLS to the production fixture's in-process HTTP transport.
    class Bridge(BaseHTTPRequestHandler):
        def do_GET(self):
            result = p.http.request(
                self.command,
                self.path,
                headers={
                    "Authorization": self.headers["Authorization"],
                    "Content-Type": "application/json",
                },
                content=self.rfile.read(int(self.headers.get("Content-Length", 0))),
            )
            data = result.json()
            if self.path == "/api/v1/client" and result.is_success:
                data["trusted_keys"]["public_url"] = api
            if self.path == "/api/v1/requests" and result.is_success:
                w.saved = {
                    **data,
                    "signed_payload": p.sdk._verify(data["request_jws"], "3a.request.v1"),
                }
            if self.path.endswith("/consume") and w.tamper:
                data["grant_jws"] += "bad"
            self.send_response(result.status_code)
            self.end_headers()
            self.wfile.write(json.dumps(data).encode())

        do_POST = do_GET

    cert, key = tmp_path / "cert.pem", tmp_path / "key.pem"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=localhost",
            "-addext",
            "subjectAltName=IP:127.0.0.1",
            "-keyout",
            key,
            "-out",
            cert,
        ],
        check=True,
        capture_output=True,
    )
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(cert, key)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = str(s.getsockname()[1])
    w.site = "http://127.0.0.1:" + port
    with serving(Bridge, tls) as api, serving(Echo) as upstream:
        config = tmp_path / "protector.json"
        w.cmd = [
            binary,
            "cli",
            "--config",
            config,
            "--ca",
            cert,
            "--client-id",
            p.client_id,
            "--api",
            api,
            "--site",
            w.site,
            "--port",
            port,
            "--upstream",
            upstream,
            "--ttl",
            str(getattr(request, "param", 900)),
            "--user",
            "operator",
        ]
        subprocess.run(w.cmd, input=p.token.encode(), check=True)
        assert config.stat().st_mode & 0o777 == 0o600
        assert json.loads(config.read_text())["SubjectID"] == p.subject_id
        with (
            subprocess.Popen([binary, "serve", "--config", config]) as proc,
            httpx.Client(base_url=w.site, trust_env=False) as client,
        ):
            try:
                for _ in range(100):
                    assert proc.poll() is None
                    try:
                        assert client.get("/").status_code == 401
                        break
                    except httpx.ConnectError:
                        time.sleep(0.05)
                else:
                    pytest.fail("startup timeout")
                w.client = client
                yield w
            finally:
                w.release.set()
                proc.terminate()
                proc.wait(timeout=35)


def manage(w, op, value):
    return w.client.post("/_cgi_auth/" + op, headers={"Origin": w.site, "X-AnyAuth": value})


@pytest.mark.parametrize("kind", ["cookie", "bearer"])
def test_proxy(web, kind):
    w = web
    client = w.client
    assert client.post("/a", headers={"Authorization": "Bearer bad"}).status_code == 401
    assert client.post("/_cgi_auth/start", headers={"X-AnyAuth": kind}).status_code == 403
    start = manage(w, "start", kind).json()
    assert start["code"] == w.saved["binding_code"]
    assert w.saved["signed_payload"]["context"]["credential"] == kind
    assert manage(w, "poll", "wrong").status_code == 410
    assert not w.calls
    w.p.device.decide(w.saved).raise_for_status()
    issued = manage(w, "poll", start["handle"])
    assert issued.status_code == 200
    assert manage(w, "poll", start["handle"]).status_code == 410
    headers = {"X-AnyAuth-User": "fake", "Connection": "x-hop", "X-Hop": "ignore"}
    if kind == "bearer":
        assert not client.cookies
        headers["Authorization"] = "Bearer " + issued.json()["access_token"]
    else:
        assert "HttpOnly" in issued.headers["set-cookie"]
        token = client.cookies["anyauth_access"]
        assert client.post("/", headers={"Authorization": "Bearer " + token}).status_code == 401
    client.cookies.set("app", "test")
    result = client.post("/a%2Fb?q=a&q=b", content=b"data", headers=headers)
    assert result.status_code == 200 and result.content == b"protected content"
    assert result.headers.get_list("set-cookie") == ["app=1", "other=2"]
    [(path, forwarded, body)] = w.calls
    assert path == "/a%2Fb?q=a&q=b" and body == b"data"
    assert forwarded["Cookie"] == "app=test"
    assert not {"authorization", "x-anyauth-user", "x-hop"} & {k.lower() for k in forwarded}
    assert forwarded["Host"] == w.site.split("//")[1]
    with ThreadPoolExecutor(9) as pool:
        slow = pool.submit(client.get, "/slow", headers=headers)
        assert w.slow.wait(2)
        fast = [pool.submit(client.get, "/fast", headers=headers) for _ in range(8)]
        assert all(task.result(timeout=2).status_code == 200 for task in fast)
        assert not slow.done()
        w.release.set()
        assert slow.result().status_code == 200
    manage(w, "logout", "cookie")
    assert client.post("/").status_code == 401


@pytest.mark.parametrize("case,expected", [("deny", 403), ("tamper", 502), ("pending", 202)])
def test_no_session(web, case, expected):
    w = web
    handle = manage(w, "start", "cookie").json()["handle"]
    if case == "deny":
        w.p.device.decide(w.saved, "deny").raise_for_status()
    if case == "tamper":
        w.tamper = True
        w.p.device.decide(w.saved).raise_for_status()
    assert manage(w, "poll", handle).status_code == expected
    assert not w.client.cookies and w.client.post("/").status_code == 401 and not w.calls


def test_unavailable_user(web):
    result = subprocess.run(
        [*web.cmd[:-1], "unknown"], input=web.p.token.encode(), capture_output=True
    )
    assert result.returncode != 0 and b"user not authorized" in result.stderr


def test_browser(web):
    api = pytest.importorskip("playwright.sync_api")
    with api.sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        url = web.site + "/original?x=1"
        assert page.goto(url).status == 401
        page.get_by_role("button").click()
        page.wait_for_selector("#code:not(:empty)")
        assert page.locator("#code").inner_text() == web.saved["binding_code"]
        web.p.device.decide(web.saved).raise_for_status()
        page.get_by_text("protected content").wait_for(timeout=12000)
        assert page.url == url
        browser.close()


@pytest.mark.parametrize("web", [2], indirect=True)
def test_expired_bearer(web):
    handle = manage(web, "start", "bearer").json()["handle"]
    web.p.device.decide(web.saved).raise_for_status()
    token = manage(web, "poll", handle).json()["access_token"]
    headers = {"Authorization": "Bearer " + token}
    assert web.client.get("/", headers=headers).status_code == 200
    time.sleep(2.1)
    assert web.client.get("/", headers=headers).status_code == 401
    assert len(web.calls) == 1
