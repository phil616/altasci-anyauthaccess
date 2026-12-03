"""Production profile against PostgreSQL with a non-owner runtime database role."""

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from types import SimpleNamespace

import httpx
import jwt
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError

from anyauth.protocol.crypto import (
    digest,
    generate_key,
    public_hash,
    public_pem,
    random_token,
    sign,
)
from anyauth.sdk import AccessSDK
from anyauth.server.cli import create_enrollment
from anyauth.server.config import Settings
from anyauth.server.database import db_now
from anyauth.server.keys import SigningKeys, initialize_keys
from anyauth.server.main import create_app
from anyauth.server.models import AccessClient, Device, DeviceKey, RateLimitBucket, Subject


class ApprovalDevice:
    def __init__(self, http, enrollment_token, issuer):
        self.http, self.issuer = http, issuer
        self.key = generate_key()
        challenge = http.post(
            "/api/v1/enrollment/challenge", json={"enrollment_token": enrollment_token}
        ).json()
        pem = public_pem(self.key)
        proof = {
            "typ": "3a.enrollment.v1",
            "enrollment_id": challenge["enrollment_id"],
            "subject_id": challenge["subject_id"],
            "challenge": challenge["challenge"],
            "capability": "approval",
            "public_key_sha256": public_hash(pem),
        }
        body = {
            "enrollment_token": enrollment_token,
            "device_name": "Operator device",
            "platform": "android",
            "keys": [
                {
                    "capability": "approval",
                    "public_key_pem": pem,
                    "proof_jws": sign(proof, self.key),
                }
            ],
        }
        response = http.post("/api/v1/enrollment/complete", json=body)
        assert response.status_code == 201, response.text
        self.configuration = response.json()
        self.token = self.configuration["device_token"]

    @property
    def headers(self):
        return {"Authorization": "Bearer " + self.token}

    def proof(self, saved, decision="approve", **changes):
        p = saved["signed_payload"]
        payload = {
            "typ": "3a.proof.v1",
            "iss": self.configuration["device_id"],
            "aud": self.issuer,
            "subject_id": self.configuration["subject_id"],
            "key_id": self.configuration["keys"][0]["key_id"],
            "request_id": saved["request_id"],
            "request_hash": saved["request_hash"],
            "challenge": p["challenge"],
            "client_nonce": p["client_nonce"],
            "method": "approval",
            "decision": decision,
            "assurance": "device_key",
            "iat": int(__import__("time").time()),
            "exp": p["exp"],
        }
        payload.update(changes)
        return {
            "key_id": self.configuration["keys"][0]["key_id"],
            "proof_jws": sign(payload, self.key),
        }

    def decide(self, saved, decision="approve", **changes):
        return self.http.post(
            f"/api/v1/device/requests/{saved['request_id']}/proof",
            headers=self.headers,
            json=self.proof(saved, decision, **changes),
        )


@pytest.fixture
def production(env):
    # A test-specific low-privilege role proves runtime has no schema ownership or audit UPDATE.
    url = make_url(env.settings.database_url)
    role, password = "runtime_" + uuid.uuid4().hex, random_token()
    admin = create_engine(url, hide_parameters=True)
    with admin.begin() as connection:
        from anyauth.server.provisioning import provision_runtime

        provision_runtime(connection, role, password)
    db_url = url.set(username=role, password=password).render_as_string(hide_password=False)
    settings = Settings(
        _env_file=None,
        app_env="production",
        database_url=db_url,
        public_url="https://auth.example.test",
        web_origins=["https://console.example.test"],
        web_login_per_minute=5,
        allowed_hosts=["auth.example.test", "localhost"],
        server_issuer="company-authorization",
        server_private_key=env.settings.server_private_key,
        server_public_key=env.settings.server_public_key,
        enable_mock_authentication=False,
    )
    with env.sessions.begin() as s:
        subject = Subject(username="operator", display_name="Operator")
        s.add(subject)
        s.flush()
        token = random_token()
        client = AccessClient(
            name="publishing-service",
            token_hash=digest(token),
            allowed_subjects=[str(subject.id)],
            allowed_actions=["documents.publish"],
            allowed_methods=["approval"],
            allowed_assurances=["device_key"],
        )
        s.add(client)
        s.flush()
        subject_id, client_id = str(subject.id), str(client.id)
        enrollment = create_enrollment(s, subject)
    app = create_app(settings)
    with TestClient(app, base_url="https://auth.example.test") as http:

        def dispatch(request):
            response = http.request(
                request.method,
                request.url.path + ("?" + request.url.query.decode() if request.url.query else ""),
                headers=dict(request.headers),
                content=request.content,
            )
            return httpx.Response(
                response.status_code, content=response.content, headers=dict(response.headers)
            )

        sdk = AccessSDK(
            "https://auth.example.test",
            client_id,
            token,
            settings.server_public_key.read_text(),
            issuer=settings.server_issuer,
            transport=httpx.MockTransport(dispatch),
        )
        device = ApprovalDevice(http, enrollment["enrollment_token"], settings.server_issuer)
        yield SimpleNamespace(
            http=http,
            sdk=sdk,
            device=device,
            settings=settings,
            sessions=env.sessions,
            app=app,
            client_id=client_id,
            subject_id=subject_id,
            token=token,
            env=env,
        )
    with admin.begin() as connection:
        connection.exec_driver_sql(
            sql.SQL("DROP OWNED BY {}").format(sql.Identifier(role)).as_string()
        )
        connection.exec_driver_sql(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)).as_string())
    admin.dispose()


def operation(p, context=None):
    return p.sdk.create(
        p.subject_id,
        "documents.publish",
        title="Publish document",
        context=context or {"document_id": "doc-42"},
    )


def test_real_manual_approval_without_mock(production):
    p = production
    saved = operation(p)
    assert p.settings.enable_mock_authentication is False
    assert p.device.decide(saved).status_code == 200
    result = p.sdk.consume(saved)
    payload = p.sdk.verify_grant(result["grant_jws"], saved)
    assert payload["assurance"] == "device_key"
    assert payload["method"] == "approval"
    assert p.sdk.status(saved["request_id"])["status"] == "consumed"
    assert p.device.decide(saved).status_code == 409


def test_pending_request_is_signed_and_subject_scoped(production):
    p = production
    saved = operation(p)
    response = p.http.get("/api/v1/device/requests", headers=p.device.headers)
    assert response.json()["requests"][0]["request_hash"] == saved["request_hash"]
    assert jwt.get_unverified_header(saved["request_jws"])["kid"] == public_hash(
        p.settings.server_public_key.read_text()
    )


@pytest.mark.parametrize("forwarded_proto", [None, "http", "https"])
def test_production_http_backend_supports_approval_without_scheme_check(
    production, forwarded_proto
):
    p = production
    p.http.base_url = httpx.URL("http://auth.example.test")
    if forwarded_proto:
        p.http.headers["X-Forwarded-Proto"] = forwarded_proto
    assert p.http.get("/").status_code == 404
    assert p.http.get("/assets/index.js").status_code == 404
    saved = operation(p)
    pending = p.http.get("/api/v1/device/requests", headers=p.device.headers)
    assert pending.status_code == 200
    assert pending.json()["requests"][0]["request_id"] == saved["request_id"]
    assert p.device.decide(saved).status_code == 200
    result = p.sdk.consume(saved)
    assert p.sdk.verify_grant(result["grant_jws"], saved)["assurance"] == "device_key"


def test_production_host_and_documentation_boundaries(production):
    p = production
    assert p.http.get("/openapi.json").status_code == 404
    assert p.http.get("/healthz/live", headers={"Host": "attacker.invalid"}).status_code == 400
    assert p.http.get("/healthz/ready").status_code == 200


def test_security_headers_and_redacted_validation(production):
    p = production
    response = p.http.post(
        "/api/v1/requests", headers={"Authorization": "Bearer " + p.token}, json={"secret": p.token}
    )
    assert response.status_code == 422
    assert p.token not in response.text
    assert response.headers["cache-control"] == "no-store"
    assert "max-age=" in response.headers["strict-transport-security"]
    assert len(response.headers["x-request-id"]) >= 8


def test_body_limit_enforces_size_before_validation(production):
    response = production.http.post("/api/v1/enrollment/challenge", content=b"x" * 65537)
    assert response.status_code == 413


def test_rate_limit_is_shared_across_app_instances(production):
    p = production
    with p.sessions.begin() as s:
        s.execute(__import__("sqlalchemy").delete(RateLimitBucket))
    p.settings.rate_limit_per_minute = 1
    second_app = create_app(p.settings)
    with TestClient(second_app, base_url="https://auth.example.test") as second:
        assert p.http.get("/api/v1/device/requests", headers=p.device.headers).status_code == 200
        result = second.get("/api/v1/device/requests", headers=p.device.headers)
        assert result.status_code == 429
        assert result.headers["retry-after"] == "60"


@pytest.mark.parametrize("target", ["client", "device"])
def test_expired_credentials_rejected(production, target):
    p = production
    with p.sessions.begin() as s:
        model, identity = (
            (AccessClient, p.client_id)
            if target == "client"
            else (Device, p.device.configuration["device_id"])
        )
        s.get(model, uuid.UUID(identity)).token_expires_at = db_now(s) - timedelta(seconds=1)
    if target == "client":
        response = p.http.get(
            "/api/v1/requests/" + str(uuid.uuid4()), headers={"Authorization": "Bearer " + p.token}
        )
    else:
        response = p.http.get("/api/v1/device/requests", headers=p.device.headers)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "CREDENTIAL_EXPIRED"


def test_token_rotation_requires_key_and_old_token_is_revoked(production):
    p = production
    now = int(__import__("time").time())
    payload = {
        "typ": "3a.credential.v1",
        "iss": p.device.configuration["device_id"],
        "aud": p.settings.server_issuer,
        "key_id": p.device.configuration["keys"][0]["key_id"],
        "operation": "rotate_device_token",
        "token_hash": digest(p.device.token),
        "iat": now,
        "exp": now + 60,
    }
    body = {"key_id": payload["key_id"], "proof_jws": sign(payload, generate_key())}
    assert (
        p.http.post("/api/v1/device/token/rotate", headers=p.device.headers, json=body).status_code
        == 400
    )
    body["proof_jws"] = sign(payload, p.device.key)
    response = p.http.post("/api/v1/device/token/rotate", headers=p.device.headers, json=body)
    assert response.status_code == 200
    assert p.http.get("/api/v1/device/requests", headers=p.device.headers).status_code == 401
    p.device.token = response.json()["device_token"]
    assert p.http.get("/api/v1/device/requests", headers=p.device.headers).status_code == 200
    assert (
        p.http.post("/api/v1/device/token/rotate", headers=p.device.headers, json=body).status_code
        == 400
    )


def test_simulated_proof_cannot_satisfy_production_request(production):
    saved = operation(production)
    result = production.device.decide(saved, assurance="simulated")
    assert result.status_code == 400
    assert production.sdk.status(saved["request_id"])["status"] == "pending"


def test_request_cannot_downgrade_to_mock(production):
    p = production
    saved = operation(p)
    for changes in ({"required_assurance": "simulated"}, {"required_method": "fingerprint_mock"}):
        original = saved["original"] | {"client_nonce": random_token()} | changes
        response = p.http.post(
            "/api/v1/requests", headers={"Authorization": "Bearer " + p.token}, json=original
        )
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "METHOD_UNAVAILABLE"


def test_android_enrollment_does_not_elevate_biometric_claims(production):
    p = production
    with p.sessions() as s:
        key = s.get(DeviceKey, uuid.UUID(p.device.configuration["keys"][0]["key_id"]))
        assert key.assurance == "device_key"
        assert key.capability == "approval"


def test_revocation_after_approval_blocks_grant(production):
    p = production
    saved = operation(p)
    assert p.device.decide(saved).status_code == 200
    with p.sessions.begin() as s:
        s.get(Device, uuid.UUID(p.device.configuration["device_id"])).enabled = False
    with pytest.raises(httpx.HTTPStatusError) as result:
        p.sdk.consume(saved)
    assert result.value.response.status_code == 403


def test_client_policy_change_after_approval_blocks_grant(production):
    p = production
    saved = operation(p)
    assert p.device.decide(saved).status_code == 200
    with p.sessions.begin() as s:
        s.get(AccessClient, uuid.UUID(p.client_id)).allowed_actions = []
    with pytest.raises(httpx.HTTPStatusError) as result:
        p.sdk.consume(saved)
    assert result.value.response.status_code == 403


def test_context_cannot_be_changed_after_approval(production):
    p = production
    saved = operation(p, {"amount": True})
    assert p.device.decide(saved).status_code == 200
    saved["original"]["context"]["amount"] = 1
    with pytest.raises(ValueError, match="original business parameters"):
        p.sdk.consume(saved)
    assert p.sdk.status(saved["request_id"])["status"] == "approved"


def test_concurrent_grant_consumption_one_success(production):
    p = production
    saved = operation(p)
    assert p.device.decide(saved).status_code == 200

    def consume(_):
        try:
            return p.sdk.consume(saved)["status"]
        except httpx.HTTPStatusError as exc:
            return exc.response.status_code

    with ThreadPoolExecutor(max_workers=10) as pool:
        statuses = list(pool.map(consume, range(10)))
    assert statuses.count("consumed") == 1
    assert statuses.count(409) == 9


def test_runtime_audit_is_append_only(production):
    with production.app.state.sessions.begin() as s:
        with pytest.raises(DBAPIError):
            s.execute(text("UPDATE audit_logs SET event_type=event_type"))


def test_production_initialization_creates_no_accounts(production):
    p = production
    with p.sessions() as s:
        before = list(s.scalars(select(Subject.id)))
    initialize_keys(p.settings)
    assert "kid" in SigningKeys(p.settings).manifest()["keys"][0]
    with p.sessions() as s:
        assert list(s.scalars(select(Subject.id))) == before


@pytest.mark.parametrize(
    "changes",
    [
        {"enable_mock_authentication": True},
        {"public_url": "http://auth.example.test"},
        {"allowed_hosts": ["*"]},
        {"server_issuer": "3a-mvp"},
        {"database_url": "postgresql+psycopg://x:dev-password@localhost/db"},
    ],
)
def test_invalid_production_configuration_fails_closed(production, changes):
    values = production.settings.model_dump() | changes
    with pytest.raises(ValueError):
        Settings(_env_file=None, **values)


def test_production_signing_key_permissions_required(production):
    p = production
    p.settings.server_private_key.chmod(0o644)
    try:
        with pytest.raises(ValueError, match="owner-only"):
            SigningKeys(p.settings)
    finally:
        p.settings.server_private_key.chmod(0o600)


def test_jws_nbf_is_validated_against_database_time():
    key = generate_key()
    from anyauth.protocol.crypto import verify

    token = sign({"typ": "3a.proof.v1", "iat": 1, "exp": 100, "nbf": 50}, key)
    with pytest.raises(ValueError):
        verify(token, key.public_key(), "3a.proof.v1", now=10)


def test_business_transaction_rolls_back_operation_and_grant_ledger(production):
    from sqlalchemy import Column, MetaData, String, Table

    from anyauth.sdk.transactions import consume_and_apply
    from anyauth.sdk.transactions import metadata as ledger_metadata

    p = production
    engine = create_engine(p.env.settings.database_url)
    records = Table("business_documents", MetaData(), Column("id", String, primary_key=True))
    records.metadata.create_all(engine)
    ledger_metadata.create_all(engine)
    saved = operation(p)
    assert p.device.decide(saved).status_code == 200

    def fail_after_business_write(connection, context):
        connection.execute(records.insert().values(id=context["document_id"]))
        raise RuntimeError("Business operation aborted")

    with pytest.raises(RuntimeError, match="Business operation aborted"):
        with engine.begin() as connection:
            consume_and_apply(p.sdk, saved, connection, fail_after_business_write)
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM business_documents")) == 0
        assert connection.scalar(text("SELECT count(*) FROM anyauth_grant_uses")) == 0
    # Remote consumption cannot be rolled back with a business DB. Fail closed and reauthorize.
    assert p.sdk.status(saved["request_id"])["status"] == "consumed"
    engine.dispose()


def test_concurrent_key_initialization_preserves_one_identity(production, tmp_path):
    settings = production.settings.model_copy(
        update={
            "server_private_key": tmp_path / "fresh" / "private.pem",
            "server_public_key": tmp_path / "fresh" / "public.pem",
        }
    )
    with ThreadPoolExecutor(max_workers=8) as workers:
        results = list(workers.map(lambda _: initialize_keys(settings), range(8)))
    assert len({result["kid"] for result in results}) == 1
    assert SigningKeys(settings).kid == results[0]["kid"]


def test_staged_server_rotation_accepts_old_request_with_new_grant(production, tmp_path):
    from anyauth.protocol.crypto import save_key, secure_write

    p = production
    saved = operation(p)
    old_pin = p.settings.server_public_key.read_text()
    staged = tmp_path / "rotation"
    staged.mkdir(mode=0o700)
    (staged / "pins").mkdir()
    save_key(staged / "private.pem", generate_key())
    rotated_settings = p.settings.model_copy(
        update={
            "server_private_key": staged / "private.pem",
            "server_public_key": staged / "public.pem",
            "verification_keys_dir": staged / "pins",
        }
    )
    initialize_keys(rotated_settings)
    secure_write(staged / "pins" / "old.pem", old_pin)
    rotated = SigningKeys(rotated_settings)
    pins = {key["kid"]: key["public_key_pem"] for key in rotated.manifest()["keys"]}
    assert len(pins) == 2
    p.app.state.signing_keys = rotated
    sdk = AccessSDK(
        p.sdk.url,
        p.client_id,
        p.token,
        pins,
        issuer=p.settings.server_issuer,
        transport=p.sdk.transport,
    )
    assert p.device.decide(saved).status_code == 200
    result = sdk.consume(saved)
    assert jwt.get_unverified_header(result["grant_jws"])["kid"] == rotated.kid
    assert sdk.verify_grant(result["grant_jws"], saved)["request_id"] == saved["request_id"]
    with pytest.raises(ValueError, match="Unknown authorization signing key"):
        p.sdk.verify_grant(result["grant_jws"], saved)


def test_non_ascii_enrollment_token_is_rejected_as_input(production):
    response = production.http.post(
        "/api/v1/enrollment/challenge", json={"enrollment_token": "秘" * 43}
    )
    assert response.status_code == 422
    assert "秘" not in response.text


@pytest.mark.parametrize("database_permissions", ["superuser", "schema_create", "mutable_audit"])
def test_production_startup_and_cli_accept_existing_database_privileges(
    production, database_permissions, monkeypatch, capsys
):
    import json

    from anyauth.server.cli import main as operator_cli

    p = production
    url = make_url(p.settings.database_url)
    role = url.username
    schema = url.query["options"].split("=")[-1]
    admin = create_engine(p.env.settings.database_url)
    with admin.begin() as connection:
        if database_permissions == "superuser":
            connection.exec_driver_sql(
                sql.SQL("ALTER ROLE {} SUPERUSER CREATEDB CREATEROLE REPLICATION BYPASSRLS")
                .format(sql.Identifier(role))
                .as_string()
            )
        elif database_permissions == "schema_create":
            connection.exec_driver_sql(
                sql.SQL("GRANT CREATE ON SCHEMA {} TO {}")
                .format(sql.Identifier(schema), sql.Identifier(role))
                .as_string()
            )
        else:
            for table in ("audit_logs", "authentication_proofs", "authorization_grants"):
                connection.exec_driver_sql(
                    sql.SQL("GRANT UPDATE, DELETE ON {}.{} TO {}")
                    .format(sql.Identifier(schema), sql.Identifier(table), sql.Identifier(role))
                    .as_string()
                )
    admin.dispose()
    # A fresh lifespan must not reject the account; schema and DB connectivity are still checked.
    with TestClient(create_app(p.settings), base_url=p.sdk.url) as client:
        assert client.get("/healthz/ready").status_code == 200
        assert client.get("/").status_code == 404
    monkeypatch.setattr("anyauth.server.cli.Settings", lambda: p.settings)
    monkeypatch.setattr("sys.argv", ["anyauth", "check"])
    capsys.readouterr()
    operator_cli()
    result = json.loads(capsys.readouterr().out)
    assert result["environment"] == "production"
    assert result["schema"] == "initial"
