"""Protocol attack regression using production configuration and real device signatures."""

import time
import uuid

import httpx
import jwt
import pytest

from anyauth.protocol.crypto import digest, generate_key, load_key, random_token, sign
from tests.integration.test_production import production as production


@pytest.mark.parametrize(
    "field,value",
    [
        ("request_hash", "wrong"),
        ("challenge", "wrong"),
        ("client_nonce", "wrong"),
        ("request_id", str(uuid.uuid4())),
        ("subject_id", str(uuid.uuid4())),
        ("assurance", "hardware"),
        ("method", "biometric"),
        ("typ", "3a.grant.v1"),
        ("decision", "maybe"),
        ("iss", str(uuid.uuid4())),
        ("aud", "another-server"),
        ("iat", int(time.time()) + 3600),
        ("exp", int(time.time()) + 3600),
    ],
)
def test_proof_fields_cannot_be_substituted(production, field, value):
    p = production
    saved = p.sdk.create(
        p.subject_id, "documents.publish", title="Publish", context={"revision": 7}
    )
    body = p.device.proof(saved)
    payload = jwt.decode(body["proof_jws"], options={"verify_signature": False})
    payload[field] = value
    body["proof_jws"] = sign(payload, p.device.key)
    response = p.http.post(
        f"/api/v1/device/requests/{saved['request_id']}/proof", headers=p.device.headers, json=body
    )
    assert response.status_code in (400, 403)
    assert p.sdk.status(saved["request_id"])["status"] == "pending"


@pytest.mark.parametrize("attack", ["wrong_key", "unknown_key", "wrong_algorithm", "tamper"])
def test_invalid_signature_cannot_approve(production, attack):
    p = production
    saved = p.sdk.create(p.subject_id, "documents.publish")
    body = p.device.proof(saved)
    payload = jwt.decode(body["proof_jws"], options={"verify_signature": False})
    if attack == "wrong_key":
        body["proof_jws"] = sign(payload, generate_key())
    elif attack == "unknown_key":
        body["key_id"] = str(uuid.uuid4())
    elif attack == "wrong_algorithm":
        body["proof_jws"] = jwt.encode(payload, "x" * 64, algorithm="HS256")
    else:
        header, content, signature = body["proof_jws"].split(".")
        body["proof_jws"] = header + "." + content[:-3] + "e30." + signature
    response = p.http.post(
        f"/api/v1/device/requests/{saved['request_id']}/proof", headers=p.device.headers, json=body
    )
    assert response.status_code == 400
    assert p.sdk.status(saved["request_id"])["status"] == "pending"


def test_consume_binding_and_nonce_uniqueness(production):
    p = production
    saved = p.sdk.create(p.subject_id, "documents.publish")
    assert p.device.decide(saved).status_code == 200
    for field in ("request_hash", "client_nonce"):
        body = {
            "request_hash": saved["request_hash"],
            "client_nonce": saved["original"]["client_nonce"],
            field: "wrong",
        }
        assert (
            p.http.post(
                f"/api/v1/requests/{saved['request_id']}/consume",
                headers={"Authorization": "Bearer " + p.token},
                json=body,
            ).status_code
            == 400
        )
    assert p.sdk.consume(saved)["status"] == "consumed"
    with pytest.raises(httpx.HTTPStatusError):
        p.sdk.consume(saved)
    body = saved["original"] | {"context": {"substitution": True}}
    assert (
        p.http.post(
            "/api/v1/requests", headers={"Authorization": "Bearer " + p.token}, json=body
        ).status_code
        == 409
    )


def test_oversized_context_and_foreign_client_id_are_rejected(production):
    p = production
    saved = p.sdk.create(p.subject_id, "documents.publish")
    for extra in ({"context": {"data": "x" * 17000}}, {"client_id": str(uuid.uuid4())}):
        response = p.http.post(
            "/api/v1/requests",
            headers={"Authorization": "Bearer " + p.token},
            json=saved["original"] | {"client_nonce": random_token()} | extra,
        )
        assert response.status_code == 422
        assert p.token not in response.text


@pytest.mark.parametrize(
    "field,value",
    [
        ("sub", "wrong"),
        ("request_id", "wrong"),
        ("request_hash", "wrong"),
        ("client_nonce", "wrong"),
        ("action", "wrong"),
        ("method", "biometric"),
        ("assurance", "hardware"),
        ("typ", "3a.proof.v1"),
        ("aud", "wrong"),
        ("iss", "wrong"),
        ("jti", ""),
        ("exp", int(time.time()) + 9999),
    ],
)
def test_sdk_rejects_signed_but_misbound_grants(production, field, value):
    p = production
    saved = p.sdk.create(p.subject_id, "documents.publish", context={"revision": 7})
    assert p.device.decide(saved).status_code == 200
    result = p.sdk.consume(saved)
    payload = jwt.decode(result["grant_jws"], options={"verify_signature": False})
    payload[field] = value
    bad = sign(
        payload,
        load_key(p.settings.server_private_key),
        kid=jwt.get_unverified_header(result["grant_jws"])["kid"],
    )
    with pytest.raises((ValueError, jwt.PyJWTError)):
        p.sdk.verify_grant(bad, saved)


@pytest.mark.parametrize("field,value", [("action", "other.action"), ("context", {"revision": 99})])
def test_sdk_rejects_server_signed_business_substitution(production, field, value):
    from anyauth.sdk import AccessSDK

    p = production

    def intercept(request):
        response = p.sdk.transport.handle_request(request)
        body = response.json()
        payload = jwt.decode(body["request_jws"], options={"verify_signature": False})
        payload[field] = value
        body["request_jws"] = sign(
            payload,
            load_key(p.settings.server_private_key),
            kid=jwt.get_unverified_header(body["request_jws"])["kid"],
        )
        body["request_hash"] = digest(body["request_jws"])
        return httpx.Response(201, json=body)

    sdk = AccessSDK(
        p.sdk.url,
        p.client_id,
        p.token,
        p.settings.server_public_key.read_text(),
        issuer=p.settings.server_issuer,
        transport=httpx.MockTransport(intercept),
    )
    with pytest.raises(ValueError, match="original business parameters"):
        sdk.create(p.subject_id, "documents.publish", context={"revision": 7})
