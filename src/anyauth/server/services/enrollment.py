"""Transactional protocol operations. Call inside one Session transaction."""

from datetime import timedelta

import jwt
from sqlalchemy import select

from anyauth.protocol.crypto import digest, load_public, public_hash, random_token, verify
from anyauth.protocol.levels import REAL_METHODS
from anyauth.server.attestation import verify_attestation
from anyauth.server.database import db_now
from anyauth.server.errors import APIError, require
from anyauth.server.models import (
    Device,
    DeviceKey,
    Enrollment,
)

from .audit import audit
from .shared import check_subject


def check_enrollment(s, token):
    e = s.scalar(select(Enrollment).where(Enrollment.token_hash == digest(token)).with_for_update())
    require(e is not None, "UNAUTHORIZED", "Invalid enrollment credential", 401)
    require(e.used_at is None, "ENROLLMENT_ALREADY_USED", "Enrollment already used", 409)
    require(e.expires_at > db_now(s), "ENROLLMENT_EXPIRED", "Enrollment expired", 410)
    check_subject(s, e.subject_id)
    return e


def complete_enrollment(s, body, settings):
    require(
        body.platform == "android"
        or (not settings.production and settings.enable_mock_authentication),
        "FORBIDDEN",
        "Simulator enrollment is disabled",
        403,
    )
    require(
        body.platform != "android" or all(k.capability in REAL_METHODS for k in body.keys),
        "METHOD_UNAVAILABLE",
        "Android enrollment supports confirmation, password and biometric keys",
    )
    e = check_enrollment(s, body.enrollment_token)
    capabilities = [k.capability for k in body.keys]
    require(
        len(capabilities) == len(set(capabilities)) and "approval" in capabilities,
        "METHOD_MISMATCH",
        "Unique capabilities and an approval key are required",
    )
    hashes, attestations = [], []
    for key in body.keys:
        try:
            h = public_hash(key.public_key_pem)
            p = verify(key.proof_jws, load_public(key.public_key_pem), "3a.enrollment.v1")
        except (ValueError, jwt.PyJWTError, TypeError):
            raise APIError("INVALID_SIGNATURE", "Enrollment proof verification failed") from None
        require(
            all(
                p.get(k) == v
                for k, v in {
                    "enrollment_id": str(e.id),
                    "subject_id": str(e.subject_id),
                    "challenge": e.challenge,
                    "capability": key.capability,
                    "public_key_sha256": h,
                }.items()
            ),
            "INVALID_SIGNATURE",
            "Enrollment binding mismatch",
        )
        hashes.append(h)
        attestations.append(verify_attestation(key, e, settings))
    require(len(set(hashes)) == len(hashes), "METHOD_MISMATCH", "Each capability needs its own key")
    require(
        not s.scalar(select(DeviceKey.id).where(DeviceKey.public_key_sha256.in_(hashes))),
        "INVALID_SIGNATURE",
        "Public key already registered",
        409,
    )
    require(e.expires_at > db_now(s), "ENROLLMENT_EXPIRED", "Enrollment expired", 410)
    token = random_token()
    device = Device(
        subject_id=e.subject_id,
        name=body.device_name,
        platform=body.platform,
        token_hash=digest(token),
        token_expires_at=db_now(s) + timedelta(days=settings.device_token_ttl_days),
    )
    s.add(device)
    s.flush()
    keys = []
    for key, h, attestation in zip(body.keys, hashes, attestations, strict=True):
        row = DeviceKey(
            device_id=device.id,
            capability=key.capability,
            public_key_pem=key.public_key_pem,
            public_key_sha256=h,
            assurance="device_key" if body.platform == "android" else "simulated",
            attestation=attestation,
        )
        s.add(row)
        s.flush()
        keys.append(
            {
                "key_id": str(row.id),
                "capability": row.capability,
                "attestation_verified": attestation.get("verified", False),
            }
        )
    e.used_at = db_now(s)
    audit(s, "device.enrolled", "device", device.id, capabilities=capabilities)
    return {
        "device_id": str(device.id),
        "subject_id": str(device.subject_id),
        "device_token": token,
        "device_token_expires_at": int(device.token_expires_at.timestamp()),
        "keys": keys,
    }
