"""Transactional protocol operations. Call inside one Session transaction."""

import json
import secrets
import uuid
from datetime import UTC, datetime

import jwt
from sqlalchemy import func, select

from anyauth.protocol.crypto import digest, load_public, random_token, verify
from anyauth.protocol.levels import REAL_METHODS, meets_level
from anyauth.server.attestation import check_registered_key_policy
from anyauth.server.database import db_now
from anyauth.server.errors import APIError, require
from anyauth.server.models import (
    AccessClient,
    AuthenticationProof,
    AuthorizationRequest,
    DeviceKey,
    Subject,
)

from .audit import audit
from .shared import available_keys, check_open, check_subject


def create_request(s, client, body, settings, private_key):
    require(
        body.required_assurance != "simulated"
        or (not settings.production and settings.enable_mock_authentication),
        "METHOD_UNAVAILABLE",
        "Simulated authentication is disabled",
    )
    require(
        body.required_method in REAL_METHODS
        or (not settings.production and settings.enable_mock_authentication),
        "METHOD_UNAVAILABLE",
        "Unsupported authentication method",
    )
    check_subject(s, body.subject_id)
    require(
        body.required_method in client.allowed_methods
        and body.required_assurance in client.allowed_assurances,
        "FORBIDDEN",
        "Authentication policy outside client permissions",
        403,
    )
    require(
        meets_level(body.required_level, client.action_requirements.get(body.action, "confirm")),
        "AUTH_LEVEL_TOO_LOW",
        "Requested authentication level is below the application action policy",
        403,
    )
    active_count = s.scalar(
        select(func.count())
        .select_from(AuthorizationRequest)
        .where(
            AuthorizationRequest.client_id == client.id,
            AuthorizationRequest.status.in_(["pending", "approved"]),
            AuthorizationRequest.expires_at > func.clock_timestamp(),
        )
    )
    require(
        active_count < settings.max_pending_requests,
        "TOO_MANY_PENDING_REQUESTS",
        "Pending request limit reached",
        429,
    )
    require(
        str(body.subject_id) in client.allowed_subjects and body.action in client.allowed_actions,
        "FORBIDDEN",
        "Subject or action outside client permissions",
        403,
    )
    require(
        len(json.dumps(body.context, ensure_ascii=False, allow_nan=False).encode()) <= 16384,
        "INVALID_CONTEXT",
        "Context too large",
    )
    require(
        available_keys(s, body.subject_id, body.required_method, body.required_assurance),
        "METHOD_UNAVAILABLE",
        "No enabled device supports requested method",
    )
    require(
        not s.scalar(
            select(AuthorizationRequest.id).where(
                AuthorizationRequest.client_id == client.id,
                AuthorizationRequest.client_nonce == body.client_nonce,
            )
        ),
        "INVALID_NONCE",
        "Client nonce already used",
        409,
    )
    now = db_now(s)
    timestamp = int(now.timestamp())
    ttl = min(body.expires_in, settings.request_ttl_seconds)
    expires = datetime.fromtimestamp(timestamp + ttl, UTC)
    row = AuthorizationRequest(
        id=uuid.uuid4(),
        client_id=client.id,
        subject_id=body.subject_id,
        action=body.action,
        title=body.title,
        description=body.description,
        context=body.context,
        required_method=body.required_method,
        required_level=body.required_level,
        required_assurance=body.required_assurance,
        client_nonce=body.client_nonce,
        challenge=random_token(),
        binding_code=f"{secrets.randbelow(1000000):06}",
        created_at=now,
        expires_at=expires,
        status="pending",
    )
    payload = {
        "typ": "3a.request.v1",
        "iss": settings.server_issuer,
        "request_id": str(row.id),
        "client_id": str(client.id),
        "client_name": client.name,
        "subject_name": s.get(Subject, row.subject_id).username,
        "subject_id": str(row.subject_id),
        "action": row.action,
        "title": row.title,
        "description": row.description,
        "context": row.context,
        "required_method": row.required_method,
        "required_level": row.required_level,
        "required_assurance": row.required_assurance,
        "client_nonce": row.client_nonce,
        "challenge": row.challenge,
        "binding_code": row.binding_code,
        "iat": timestamp,
        "exp": timestamp + ttl,
    }
    row.request_jws = private_key.sign(payload)
    row.request_hash = digest(row.request_jws)
    s.add(row)
    s.flush()
    audit(s, "request.created", "client", client.id, row.id, action=row.action)
    return {
        "request_id": str(row.id),
        "status": row.status,
        "request_jws": row.request_jws,
        "request_hash": row.request_hash,
        "binding_code": row.binding_code,
        "expires_in": ttl,
    }


def submit_proof(s, device, row, body, settings):
    require(
        row.required_assurance != "simulated"
        or (not settings.production and settings.enable_mock_authentication),
        "METHOD_UNAVAILABLE",
        "Simulated authentication is disabled",
    )
    check_open(row, "pending")
    key = s.scalar(
        select(DeviceKey)
        .where(DeviceKey.id == body.key_id, DeviceKey.device_id == device.id)
        .with_for_update(read=True)
    )
    require(key and key.enabled and key.revoked_at is None, "INVALID_SIGNATURE", "Key unavailable")
    now = int(db_now(s).timestamp())
    try:
        p = verify(
            body.proof_jws,
            load_public(key.public_key_pem),
            "3a.proof.v1",
            issuer=str(device.id),
            audience=settings.server_issuer,
            now=now,
        )
    except (ValueError, jwt.PyJWTError, TypeError):
        raise APIError("INVALID_SIGNATURE", "Device signature verification failed") from None
    for name, value, code in [
        ("request_id", str(row.id), "INVALID_SIGNATURE"),
        ("subject_id", str(row.subject_id), "FORBIDDEN"),
        ("key_id", str(key.id), "INVALID_SIGNATURE"),
        ("request_hash", row.request_hash, "INVALID_REQUEST_HASH"),
        ("challenge", row.challenge, "INVALID_CHALLENGE"),
        ("client_nonce", row.client_nonce, "INVALID_NONCE"),
        ("assurance", key.assurance, "METHOD_MISMATCH"),
    ]:
        require(p.get(name) == value, code, "Proof binding mismatch: " + name)
    require(p.get("decision") in ("approve", "deny"), "INVALID_SIGNATURE", "Invalid decision")
    expected_method = "approval" if p["decision"] == "deny" else row.required_method
    require(
        key.assurance == row.required_assurance,
        "METHOD_MISMATCH",
        "Key assurance does not satisfy request",
    )
    require(
        p.get("method") == key.capability == expected_method,
        "METHOD_MISMATCH",
        "Key capability does not satisfy request",
    )
    expected_level = "confirm" if p["decision"] == "deny" else row.required_level
    require(
        p.get("auth_level", "confirm") == expected_level,
        "AUTH_LEVEL_MISMATCH",
        "Authentication proof level does not satisfy request",
        403,
    )
    if p["decision"] == "approve":
        client = s.get(AccessClient, row.client_id, with_for_update={"read": True})
        require(
            meets_level(row.required_level, client.action_requirements.get(row.action, "confirm")),
            "AUTH_LEVEL_TOO_LOW",
            "Application action policy increased; create a new request",
            403,
        )
        if row.required_level != "confirm":
            check_registered_key_policy(key.attestation, settings)
            require(
                key.attestation.get("level") == row.required_level,
                "AUTH_LEVEL_MISMATCH",
                "Registered key level does not match request",
                403,
            )
    require(
        p["iat"] >= int(row.created_at.timestamp()) and p["exp"] <= int(row.expires_at.timestamp()),
        "INVALID_SIGNATURE",
        "Proof validity outside request window",
    )
    require(row.expires_at > db_now(s), "REQUEST_EXPIRED", "Request expired", 410)
    row.status = "approved" if p["decision"] == "approve" else "denied"
    if row.status == "approved":
        row.approved_at = db_now(s)
    s.add(
        AuthenticationProof(
            request_id=row.id,
            device_id=device.id,
            key_id=key.id,
            proof_jws=body.proof_jws,
            decision=p["decision"],
        )
    )
    audit(s, "request." + row.status, "device", device.id, row.id, method=p["method"])
    return {"request_id": str(row.id), "status": row.status}


def status_result(s, row):
    result = {
        "request_id": str(row.id),
        "status": row.status,
        "request_hash": row.request_hash,
        "required_level": row.required_level,
    }
    proof = s.scalar(select(AuthenticationProof).where(AuthenticationProof.request_id == row.id))
    if proof:
        key = s.get(DeviceKey, proof.key_id)
        result.update(
            device_id=str(proof.device_id),
            method=key.capability,
            assurance=key.assurance,
            proof_jws=proof.proof_jws,
        )
    return result
