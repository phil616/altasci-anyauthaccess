"""End-to-end authorization grades with cryptographically attested test-CA keys."""

import time
import uuid
from types import SimpleNamespace

import httpx
import pytest

from anyauth.protocol.crypto import generate_key, public_hash, public_pem, sign
from anyauth.protocol.levels import LEVEL_METHOD, REAL_METHODS
from anyauth.server.cli import create_enrollment
from anyauth.server.models import AccessClient, Subject
from tests.attestation import certificate_chain, trust_settings
from tests.integration.test_production import production as production


class GradedDevice:
    def __init__(self, p, authority):
        self.p = p
        with p.sessions.begin() as s:
            token = create_enrollment(s, s.get(Subject, uuid.UUID(p.subject_id)))[
                "enrollment_token"
            ]
        challenge = p.http.post(
            "/api/v1/enrollment/challenge", json={"enrollment_token": token}
        ).json()
        enrollment = SimpleNamespace(
            id=challenge["enrollment_id"], challenge=challenge["challenge"]
        )
        self.keys = {method: generate_key() for method in REAL_METHODS}
        entries = []
        for capability, key in self.keys.items():
            pem = public_pem(key)
            payload = {
                "typ": "3a.enrollment.v1",
                "enrollment_id": challenge["enrollment_id"],
                "subject_id": p.subject_id,
                "challenge": challenge["challenge"],
                "capability": capability,
                "public_key_sha256": public_hash(pem),
            }
            entries.append(
                {
                    "capability": capability,
                    "public_key_pem": pem,
                    "proof_jws": sign(payload, key),
                    "attestation_chain": []
                    if capability == "approval" or authority is None
                    else certificate_chain(key, capability, enrollment, authority),
                }
            )
        result = p.http.post(
            "/api/v1/enrollment/complete",
            json={
                "enrollment_token": token,
                "device_name": "Attested Android",
                "platform": "android",
                "keys": entries,
            },
        )
        assert result.status_code == 201, result.text
        self.config = result.json()
        self.registered = {key["capability"]: key for key in self.config["keys"]}

    def decide(self, saved, *, decision="approve", method=None, **changes):
        payload = saved["signed_payload"]
        method = method or ("approval" if decision == "deny" else payload["required_method"])
        key_id = self.registered[method]["key_id"]
        proof = {
            "typ": "3a.proof.v1",
            "iss": self.config["device_id"],
            "aud": self.p.settings.server_issuer,
            "subject_id": self.p.subject_id,
            "key_id": key_id,
            "request_id": saved["request_id"],
            "request_hash": saved["request_hash"],
            "challenge": payload["challenge"],
            "client_nonce": payload["client_nonce"],
            "method": method,
            "auth_level": "confirm" if decision == "deny" else payload["required_level"],
            "decision": decision,
            "assurance": "device_key",
            "iat": int(time.time()),
            "exp": payload["exp"],
            **changes,
        }
        return self.p.http.post(
            f"/api/v1/device/requests/{saved['request_id']}/proof",
            headers={"Authorization": "Bearer " + self.config["device_token"]},
            json={"key_id": key_id, "proof_jws": sign(proof, self.keys[method])},
        )


@pytest.fixture
def graded(production, tmp_path):
    p = production
    authority = trust_settings(p.settings, tmp_path)
    with p.sessions.begin() as s:
        s.get(AccessClient, uuid.UUID(p.client_id)).allowed_methods = list(REAL_METHODS)
    return p, GradedDevice(p, authority)


def test_default_challenge_has_no_attestation_dependency(production):
    p = production
    assert p.settings.android_require_key_attestation is False
    with p.sessions.begin() as s:
        token = create_enrollment(s, s.get(Subject, uuid.UUID(p.subject_id)))["enrollment_token"]
    result = p.http.post("/api/v1/enrollment/challenge", json={"enrollment_token": token})
    assert result.status_code == 200
    assert result.json()["attestation_required"] is False
    # Older Android 0.4.2 clients still check this compatibility field.
    assert result.json()["attestation_status_available"] is True


@pytest.mark.parametrize("level", ["confirm", "password", "bio"])
def test_each_grade_uses_its_own_registered_key_and_signed_grant(graded, level):
    p, device = graded
    saved = p.sdk.create(p.subject_id, "documents.publish", title="Publish", req=level)
    assert saved["signed_payload"]["required_method"] == LEVEL_METHOD[level]
    assert device.decide(saved).status_code == 200
    grant = p.sdk.consume(saved)
    claims = p.sdk.verify_grant(grant["grant_jws"], saved)
    assert claims["auth_level"] == level
    assert claims["method"] == LEVEL_METHOD[level]


def test_confirmation_key_cannot_satisfy_biometric_request(graded):
    p, device = graded
    saved = p.sdk.create(p.subject_id, "documents.publish", title="Publish", req="bio")
    result = device.decide(saved, method="approval")
    assert result.status_code == 400 and result.json()["error"]["code"] == "METHOD_MISMATCH"
    assert p.sdk.status(saved["request_id"])["status"] == "pending"
    assert device.decide(saved, auth_level="confirm").status_code == 403
    assert device.decide(saved, decision="deny").status_code == 200
    assert p.sdk.status(saved["request_id"])["status"] == "denied"


def test_action_minimum_is_checked_at_creation_approval_and_consumption(graded):
    p, device = graded
    saved = p.sdk.create(p.subject_id, "documents.publish", title="Publish", req="password")
    assert device.decide(saved).status_code == 200
    pending = p.sdk.create(p.subject_id, "documents.publish", title="Another", req="confirm")
    with p.sessions.begin() as s:
        s.get(AccessClient, uuid.UUID(p.client_id)).action_requirements = {
            "documents.publish": "bio"
        }
    with pytest.raises(httpx.HTTPStatusError) as error:
        p.sdk.create(p.subject_id, "documents.publish", title="Too low", req="password")
    assert error.value.response.json()["error"]["code"] == "AUTH_LEVEL_TOO_LOW"
    assert device.decide(pending).status_code == 403
    with pytest.raises(httpx.HTTPStatusError) as error:
        p.sdk.consume(saved)
    assert error.value.response.status_code == 403
    high = p.sdk.create(p.subject_id, "documents.publish", title="Sufficient", req="bio")
    assert device.decide(high).status_code == 200
    assert p.sdk.consume(high)["status"] == "consumed"


@pytest.mark.parametrize("level", ["confirm", "password", "bio"])
def test_production_default_completes_all_grades_without_external_services(
    production, monkeypatch, level
):
    p = production

    def external_request(*args, **kwargs):
        pytest.fail("Default authentication must not make an external HTTP request")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", external_request)
    with p.sessions.begin() as s:
        s.get(AccessClient, uuid.UUID(p.client_id)).allowed_methods = list(REAL_METHODS)
    device = GradedDevice(p, None)
    assert all(not key["attestation_verified"] for key in device.config["keys"])
    saved = p.sdk.create(
        p.subject_id, "documents.publish", title="Local system authentication", req=level
    )
    if level != "confirm":
        assert device.decide(saved, method="approval").status_code == 400
        assert device.decide(saved, auth_level="confirm").status_code == 403
        assert p.sdk.status(saved["request_id"])["status"] == "pending"
    assert device.decide(saved).status_code == 200
    result = p.sdk.consume(saved)
    assert p.sdk.verify_grant(result["grant_jws"], saved)["auth_level"] == level


def test_switching_to_strict_policy_rejects_existing_local_keys(production):
    p = production
    with p.sessions.begin() as s:
        s.get(AccessClient, uuid.UUID(p.client_id)).allowed_methods = list(REAL_METHODS)
    device = GradedDevice(p, None)
    saved = p.sdk.create(p.subject_id, "documents.publish", title="Local", req="bio")
    assert device.decide(saved).status_code == 200
    p.settings.android_require_key_attestation = True
    with pytest.raises(httpx.HTTPStatusError) as error:
        p.sdk.consume(saved)
    assert error.value.response.status_code == 403
