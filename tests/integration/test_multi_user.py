"""Multiple users share one production service and business integration, not device keys."""

import uuid
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import httpx
import pytest

from anyauth.protocol.crypto import digest, random_token
from anyauth.sdk import AccessSDK
from anyauth.server.cli import create_enrollment
from anyauth.server.database import db_now
from anyauth.server.models import AccessClient, Device, Subject
from tests.integration.test_production import ApprovalDevice
from tests.integration.test_production import production as production


@pytest.fixture
def users(production):
    p = production
    other_token = random_token()
    with p.sessions.begin() as session:
        bob = Subject(username="bob", display_name="Bob")
        session.add(bob)
        session.flush()
        bob_id = str(bob.id)
        business = session.get(AccessClient, uuid.UUID(p.client_id))
        business.allowed_subjects = [p.subject_id, bob_id]
        other_business = AccessClient(
            name="bob-only-business",
            token_hash=digest(other_token),
            allowed_subjects=[bob_id],
            allowed_actions=["documents.publish"],
            allowed_methods=["approval"],
            allowed_assurances=["device_key"],
        )
        session.add(other_business)
        session.flush()
        other_client_id = str(other_business.id)
        enrollment = create_enrollment(session, bob)
    bob_device = ApprovalDevice(p.http, enrollment["enrollment_token"], p.settings.server_issuer)
    other_sdk = AccessSDK(
        p.sdk.url,
        other_client_id,
        other_token,
        p.settings.server_public_key.read_text(),
        issuer=p.settings.server_issuer,
        transport=p.sdk.transport,
    )
    ids = [p.subject_id, bob_id]
    requests = [
        p.sdk.create(subject_id, "documents.publish", context={"document_id": f"user-{index}-doc"})
        for index, subject_id in enumerate(ids)
    ]
    return SimpleNamespace(
        production=p,
        devices=[p.device, bob_device],
        subject_ids=ids,
        requests=requests,
        other_sdk=other_sdk,
    )


def test_same_business_application_routes_each_users_requests_to_their_own_device(users):
    p = users.production
    assert users.devices[0].token != users.devices[1].token
    assert (
        users.devices[0].configuration["keys"][0]["key_id"]
        != users.devices[1].configuration["keys"][0]["key_id"]
    )
    for index, device in enumerate(users.devices):
        # A caller-provided subject ID cannot override the authenticated device's owner.
        response = p.http.get(
            "/api/v1/device/requests",
            headers=device.headers,
            params={"subject_id": users.subject_ids[1 - index]},
        )
        assert response.status_code == 200
        assert [r["request_id"] for r in response.json()["requests"]] == [
            users.requests[index]["request_id"]
        ]


@pytest.mark.parametrize("attacker_index", [0, 1])
def test_users_cannot_read_or_approve_each_others_request_even_with_its_id(users, attacker_index):
    p = users.production
    device = users.devices[attacker_index]
    foreign = users.requests[1 - attacker_index]
    response = p.http.get(
        f"/api/v1/device/requests/{foreign['request_id']}", headers=device.headers
    )
    assert response.status_code == 404
    assert "request_jws" not in response.json()
    assert device.decide(foreign).status_code == 404
    assert p.sdk.status(foreign["request_id"])["status"] == "pending"


def test_other_users_key_and_subject_cannot_be_substituted_on_a_local_request(users):
    p = users.production
    alice, bob = users.devices
    request = users.requests[0]
    forged = bob.proof(request, subject_id=users.subject_ids[0])
    response = p.http.post(
        f"/api/v1/device/requests/{request['request_id']}/proof",
        headers=alice.headers,
        json=forged,
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_SIGNATURE"
    assert p.sdk.status(request["request_id"])["status"] == "pending"


def test_parallel_approvals_and_grants_remain_bound_to_each_user(users):
    p = users.production

    def finish(index):
        device, saved = users.devices[index], users.requests[index]
        assert device.decide(saved).status_code == 200
        grant = p.sdk.verify_grant(p.sdk.consume(saved)["grant_jws"], saved)
        assert grant["sub"] == users.subject_ids[index]
        assert grant["device_id"] == device.configuration["device_id"]
        assert grant["request_id"] == saved["request_id"]
        return grant["jti"]

    with ThreadPoolExecutor(max_workers=2) as workers:
        grants = list(workers.map(finish, [0, 1]))
    assert len(set(grants)) == 2
    assert all(
        p.sdk.status(saved["request_id"])["status"] == "consumed" for saved in users.requests
    )


@pytest.mark.parametrize("target", ["device", "subject"])
def test_revoking_one_users_access_does_not_disable_another_user(users, target):
    p = users.production
    with p.sessions.begin() as session:
        if target == "device":
            row = session.get(Device, uuid.UUID(users.devices[0].configuration["device_id"]))
            row.enabled, row.revoked_at = False, db_now(session)
        else:
            session.get(Subject, uuid.UUID(users.subject_ids[0])).enabled = False
    assert p.http.get("/api/v1/device/requests", headers=users.devices[0].headers).status_code in (
        403,
        404,
    )
    response = p.http.get("/api/v1/device/requests", headers=users.devices[1].headers)
    assert response.status_code == 200
    assert [r["request_id"] for r in response.json()["requests"]] == [
        users.requests[1]["request_id"]
    ]
    assert users.devices[1].decide(users.requests[1]).status_code == 200
    grant = p.sdk.verify_grant(p.sdk.consume(users.requests[1])["grant_jws"], users.requests[1])
    assert grant["sub"] == users.subject_ids[1]


def test_business_client_scope_is_separate_from_users_and_their_android_devices(users):
    p = users.production
    with pytest.raises(httpx.HTTPStatusError) as error:
        users.other_sdk.create(
            users.subject_ids[0], "documents.publish", context={"document_id": "foreign"}
        )
    assert error.value.response.status_code == 403
    alice_request = users.requests[0]
    headers = {"Authorization": "Bearer " + users.other_sdk.token}
    assert (
        p.http.get(f"/api/v1/requests/{alice_request['request_id']}", headers=headers).status_code
        == 404
    )
    assert users.devices[0].decide(alice_request).status_code == 200
    response = p.http.post(
        f"/api/v1/requests/{alice_request['request_id']}/consume",
        headers=headers,
        json={
            "request_hash": alice_request["request_hash"],
            "client_nonce": alice_request["original"]["client_nonce"],
        },
    )
    assert response.status_code == 404
    assert p.sdk.status(alice_request["request_id"])["status"] == "approved"
