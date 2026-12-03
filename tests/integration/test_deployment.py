"""Disposable production-compose smoke test; never uses an existing database or volume.

ANYAUTH_VERIFY_DEPLOYMENT=1 uv run pytest -q tests/integration/test_deployment.py
Requires the locally built anyauth:1.0.0 image, Docker and openssl. Creates temporary
localhost TLS material solely for this isolated check; not a deployment certificate.
"""

import json
import os
import ssl
import subprocess
import time
import uuid
from pathlib import Path

import httpx
import pytest

from anyauth.protocol.crypto import random_token
from anyauth.sdk import AccessSDK
from anyauth.server.config import Settings
from anyauth.server.keys import initialize_keys
from tests.integration.test_production import ApprovalDevice


@pytest.mark.skipif(
    not os.getenv("ANYAUTH_VERIFY_DEPLOYMENT"), reason="Opt-in disposable container test"
)
def test_production_compose_tls_permissions_and_approval(tmp_path):
    root = tmp_path / "secrets"
    root.mkdir(mode=0o700)
    initialize_keys(
        Settings(
            app_env="test",
            database_url="postgresql+psycopg://unused:unused@localhost/unused",
            server_private_key=root / "server-private.pem",
            server_public_key=root / "server-public.pem",
        )
    )
    (root / "verification-keys").mkdir()
    web_password = random_token()
    (root / "web-password").write_text(web_password)
    (root / "web-password").chmod(0o600)
    database_password = random_token()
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
            "/CN=localhost",
            "-addext",
            "subjectAltName=DNS:localhost",
            "-keyout",
            str(root / "tls.key"),
            "-out",
            str(root / "tls.crt"),
        ],
        check=True,
        capture_output=True,
    )
    ca = tmp_path / "test-ca.pem"
    ca.write_bytes((root / "tls.crt").read_bytes())

    # CLI programs do not log credentials. The helper only changes this test-owned directory.
    def owner(uid, gid):
        subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "--user",
                "0",
                "--entrypoint",
                "chown",
                "-v",
                f"{root}:/temporary-secrets",
                "anyauth:1.0.0",
                "-R",
                f"{uid}:{gid}",
                "/temporary-secrets",
            ],
            check=True,
            capture_output=True,
        )

    owner(10001, 10001)
    subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "--user",
            "0",
            "--entrypoint",
            "sh",
            "-v",
            f"{root}:/temporary-secrets",
            "anyauth:1.0.0",
            "-c",
            "chmod 600 /temporary-secrets/tls.key",
        ],
        check=True,
        capture_output=True,
    )
    project = "anyauth-verify-" + uuid.uuid4().hex[:10]
    override = tmp_path / "local-compose.yaml"
    override.write_text(
        'services:\n  gateway:\n    ports: !override ["127.0.0.1:18443:8443"]\n  api:\n    volumes:\n      - "'
        + str(root / "web-password")
        + ':/run/test-web-password:ro"\n    environment:\n      PUBLIC_URL: https://localhost:18443\n'
    )
    environment = {
        **os.environ,
        "PUBLIC_DOMAIN": "localhost",
        "WEB_DOMAIN": "console.localhost",
        "DATABASE_URL": f"postgresql+psycopg://anyauth_owner:{database_password}@postgres:5432/anyauth",
        "POSTGRES_PASSWORD": database_password,
        "SERVER_ISSUER": "verification-service",
        "SECRETS_DIR": str(root),
    }
    base = [
        "docker",
        "compose",
        "-p",
        project,
        "-f",
        "deploy/compose.production.yaml",
        "-f",
        str(override),
    ]

    def compose(*args, timeout=240):
        result = subprocess.run(
            [*base, *args], env=environment, capture_output=True, text=True, timeout=timeout
        )
        assert result.returncode == 0, result.stderr[-5000:]
        return result.stdout

    def operator(*args):
        return json.loads(compose("exec", "-T", "api", "anyauth", *args))

    try:
        compose("up", "-d", "--wait", "postgres")
        compose("up", "-d", "--wait", "api", "gateway")
        checked = compose("exec", "-T", "api", "anyauth", "check")
        assert json.loads(checked)["schema"] == "initial"
        operator("subject-create", "--username", "container-operator")
        operator(
            "web-account-create",
            "--subject",
            "container-operator",
            "--role",
            "admin",
            "--password-file",
            "/run/test-web-password",
        )
        credentials = operator(
            "client-create",
            "--name",
            "publisher",
            "--subject",
            "container-operator",
            "--action",
            "documents.publish",
        )
        enrollment = operator("enrollment-create", "--subject", "container-operator")
        manifest = operator("keys-export")
        origin = "https://localhost:18443"
        with httpx.Client(
            base_url=origin,
            verify=ssl.create_default_context(cafile=str(ca)),
            trust_env=False,
            timeout=10,
        ) as http:
            for _ in range(30):
                try:
                    if http.get("/healthz/ready").status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.2)
            else:
                pytest.fail("TLS gateway startup timed out")
            assert http.get("/openapi.json").status_code == 404
            assert http.get("/").status_code == 404
            assert http.get("/assets/index.js").status_code == 404
            login = http.post(
                "/web/api/auth/login",
                json={"username": "container-operator", "password": web_password},
                headers={"Origin": "https://console.localhost", "X-AnyAuth-Request": "browser"},
            )
            assert login.status_code == 200
            assert "Secure" in login.headers["set-cookie"]
            assert "HttpOnly" in login.headers["set-cookie"]
            assert http.get("/web/api/auth/me").json()["user"]["role"] == "admin"
            assert http.get("/web/api/overview").status_code == 200

            device = ApprovalDevice(http, enrollment["enrollment_token"], manifest["issuer"])
            sdk = AccessSDK(
                origin,
                credentials["client_id"],
                credentials["client_token"],
                {key["kid"]: key["public_key_pem"] for key in manifest["keys"]},
                issuer=manifest["issuer"],
                ca_bundle=str(ca),
            )
            saved = sdk.create(
                enrollment["subject_id"],
                "documents.publish",
                context={"document_id": "container-test"},
            )
            assert device.decide(saved).status_code == 200
            grant = sdk.verify_grant(sdk.consume(saved)["grant_jws"], saved)
            assert grant["assurance"] == "device_key"
            assert sdk.status(saved["request_id"])["status"] == "consumed"
        # Probe the configured role; application startup no longer imposes this policy.
        probe = compose(
            "exec",
            "-T",
            "api",
            "python",
            "-c",
            "from anyauth.server.config import Settings; from anyauth.server.database import make_engine; "
            "from sqlalchemy import text; e=make_engine(Settings().database_url); "
            "c=e.connect(); print(c.scalar(text(\"SELECT has_table_privilege('audit_logs', 'UPDATE')\")))",
        )
        assert probe.strip() == "True"
        # Restore into another database in the same disposable PostgreSQL instance.
        compose(
            "exec",
            "-T",
            "postgres",
            "pg_dump",
            "-U",
            "anyauth_owner",
            "-d",
            "anyauth",
            "--format=custom",
            "--file=/tmp/verification-backup.dump",
        )
        compose("exec", "-T", "postgres", "createdb", "-U", "anyauth_owner", "anyauth_restore")
        compose(
            "exec",
            "-T",
            "postgres",
            "pg_restore",
            "-U",
            "anyauth_owner",
            "--exit-on-error",
            "-d",
            "anyauth_restore",
            "/tmp/verification-backup.dump",
        )
        restored = compose(
            "exec",
            "-T",
            "postgres",
            "psql",
            "-U",
            "anyauth_owner",
            "-d",
            "anyauth_restore",
            "-Atc",
            "SELECT count(*) FROM authorization_grants",
        )
        assert restored.strip() == "1"

    finally:
        logs = subprocess.run(
            [*base, "logs", "--no-color"],
            env=environment,
            capture_output=True,
            text=True,
            timeout=30,
        )
        Path("test-results").mkdir(exist_ok=True)
        Path("test-results/deployment-containers.log").write_text(logs.stdout)
        try:
            subprocess.run(
                [*base, "down", "--volumes", "--remove-orphans"],
                env=environment,
                capture_output=True,
                timeout=60,
                check=True,
            )
        finally:
            owner(os.getuid(), os.getgid())
