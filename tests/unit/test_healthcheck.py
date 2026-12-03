"""Exercise the readiness probe against a real local HTTP server, including proxy bypass."""

import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from anyauth.server.healthcheck import ready


@contextmanager
def endpoint(status=200, body=b'{"status":"ok"}', expected_host="auth.example.test:8443"):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            valid = self.path == "/healthz/ready" and self.headers.get("Host") == expected_host
            self.send_response(status if valid else 400)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_readiness_checks_local_worker_with_public_host_and_bypasses_proxy(monkeypatch):
    monkeypatch.setenv("PUBLIC_URL", "https://auth.example.test:8443")
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:1")
    monkeypatch.setenv("NO_PROXY", "")
    with endpoint() as port:
        assert ready(port)


@pytest.mark.parametrize(
    "status,body",
    [
        (503, b'{"status":"ok"}'),
        (200, b'{"status":"starting"}'),
        (200, b"<html>not ready</html>"),
        (200, b"[]"),
    ],
)
def test_unhealthy_or_unexpected_responses_do_not_pass(monkeypatch, status, body):
    monkeypatch.setenv("PUBLIC_URL", "https://auth.example.test:8443")
    with endpoint(status=status, body=body) as port:
        assert not ready(port)


def test_readiness_uses_explicit_allowed_host_without_public_url(monkeypatch):
    monkeypatch.delenv("PUBLIC_URL", raising=False)
    monkeypatch.setenv("ALLOWED_HOSTS", '["health.internal"]')
    with endpoint(expected_host="health.internal") as port:
        assert ready(port)
