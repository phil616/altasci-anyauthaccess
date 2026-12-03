"""Transactional protocol operations. Call inside one Session transaction."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import select

from anyauth.protocol.levels import meets_level
from anyauth.server.attestation import check_registered_key_policy
from anyauth.server.database import db_now
from anyauth.server.errors import require
from anyauth.server.models import (
    AuthenticationProof,
    AuthorizationGrant,
    Device,
    DeviceKey,
)

from .audit import audit
from .shared import check_open, check_subject


def consume(s, client, row, body, settings, private_key):
    check_open(row, "approved")
    require(body.request_hash == row.request_hash, "INVALID_REQUEST_HASH", "Request hash mismatch")
    require(body.client_nonce == row.client_nonce, "INVALID_NONCE", "Client nonce mismatch")
    proof = s.scalar(select(AuthenticationProof).where(AuthenticationProof.request_id == row.id))
    # Shared locks serialize grant issuance with CLI device revocation.
    device = s.get(Device, proof.device_id, with_for_update={"read": True})
    key = s.get(DeviceKey, proof.key_id, with_for_update={"read": True})
    require(
        device.enabled and device.revoked_at is None and key.enabled and key.revoked_at is None,
        "DEVICE_REVOKED",
        "Approving device or key revoked",
        403,
    )
    require(
        device.token_expires_at and device.token_expires_at > db_now(s),
        "CREDENTIAL_EXPIRED",
        "Approving device credential expired",
        403,
    )
    require(
        key.assurance == row.required_assurance
        and (
            key.assurance != "simulated"
            or (not settings.production and settings.enable_mock_authentication)
        ),
        "FORBIDDEN",
        "Approving key assurance is not allowed",
        403,
    )
    require(
        row.required_method in client.allowed_methods
        and row.required_assurance in client.allowed_assurances,
        "FORBIDDEN",
        "Client authentication policy changed",
        403,
    )
    check_subject(s, row.subject_id)
    require(
        str(row.subject_id) in client.allowed_subjects and row.action in client.allowed_actions,
        "FORBIDDEN",
        "Client permissions changed",
        403,
    )
    require(
        meets_level(row.required_level, client.action_requirements.get(row.action, "confirm")),
        "AUTH_LEVEL_TOO_LOW",
        "Application action policy increased; new approval required",
        403,
    )
    if row.required_level != "confirm":
        require(
            key.capability == row.required_method
            and key.attestation.get("level") == row.required_level,
            "AUTH_LEVEL_MISMATCH",
            "Approving key authentication level changed",
            403,
        )
        check_registered_key_policy(key.attestation, settings)
    now = db_now(s)
    require(row.expires_at > now, "REQUEST_EXPIRED", "Request expired", 410)
    issued = int(now.timestamp())
    expires = min(int(row.expires_at.timestamp()), issued + settings.grant_ttl_seconds)
    grant_id = uuid.uuid4()
    payload = {
        "typ": "3a.grant.v1",
        "iss": settings.server_issuer,
        "aud": str(client.id),
        "sub": str(row.subject_id),
        "jti": str(grant_id),
        "request_id": str(row.id),
        "request_hash": row.request_hash,
        "client_nonce": row.client_nonce,
        "action": row.action,
        "method": row.required_method,
        "auth_level": row.required_level,
        "device_id": str(device.id),
        "assurance": key.assurance,
        "iat": issued,
        "exp": expires,
    }
    token = private_key.sign(payload)
    row.status, row.consumed_at = "consumed", now
    s.add(
        AuthorizationGrant(
            id=grant_id,
            request_id=row.id,
            grant_jws=token,
            issued_at=now,
            expires_at=datetime.fromtimestamp(expires, UTC),
        )
    )
    audit(s, "grant.consumed", "client", client.id, row.id, grant_id=str(grant_id))
    return {"request_id": str(row.id), "status": "consumed", "grant_jws": token}
