from uuid import UUID

import jwt
from fastapi import APIRouter, Depends, Request
from sqlalchemy import select

from anyauth.protocol.crypto import digest, load_public, random_token, verify
from anyauth.protocol.models import (
    DeviceProof,
    RotateCredential,
)
from anyauth.server import service
from anyauth.server.database import db_now
from anyauth.server.errors import APIError, require
from anyauth.server.models import AuthorizationRequest, DeviceKey


def build_router(context):
    settings, db, client_auth, device_auth = context
    router = APIRouter()

    @router.get("/api/v1/device/requests")
    def pending(
        status: str = "pending",
        limit: int = 50,
        s=Depends(db, scope="function"),
        device=Depends(device_auth),
    ):
        require(
            status == "pending" and 1 <= limit <= 100, "INVALID_REQUEST", "Invalid list parameters"
        )
        eligible_key = (
            select(DeviceKey.id)
            .where(
                DeviceKey.device_id == device.id,
                DeviceKey.enabled.is_(True),
                DeviceKey.revoked_at.is_(None),
                DeviceKey.capability == AuthorizationRequest.required_method,
                DeviceKey.assurance == AuthorizationRequest.required_assurance,
            )
            .exists()
        )
        rows = s.scalars(
            select(AuthorizationRequest)
            .where(
                AuthorizationRequest.subject_id == device.subject_id,
                AuthorizationRequest.status == "pending",
                AuthorizationRequest.expires_at > db_now(s),
                eligible_key,
            )
            .order_by(AuthorizationRequest.created_at)
            .limit(limit)
        )
        return {
            "requests": [
                {
                    "request_id": str(r.id),
                    "request_jws": r.request_jws,
                    "request_hash": r.request_hash,
                }
                for r in rows
            ]
        }

    @router.get("/api/v1/device/requests/{request_id}")
    def detail(request_id: UUID, s=Depends(db, scope="function"), device=Depends(device_auth)):
        row = service.request_for(s, request_id, device=device)
        require(
            s.scalar(
                select(DeviceKey.id).where(
                    DeviceKey.device_id == device.id,
                    DeviceKey.capability == row.required_method,
                    DeviceKey.assurance == row.required_assurance,
                    DeviceKey.enabled.is_(True),
                    DeviceKey.revoked_at.is_(None),
                )
            ),
            "METHOD_UNAVAILABLE",
            "Device lacks requested capability",
            403,
        )
        return {
            "request_id": str(row.id),
            "status": row.status,
            "request_jws": row.request_jws,
            "request_hash": row.request_hash,
        }

    @router.post("/api/v1/device/requests/{request_id}/proof")
    def proof(
        request_id: UUID,
        body: DeviceProof,
        request: Request,
        s=Depends(db, scope="function"),
        device=Depends(device_auth),
    ):
        row = service.request_for(s, request_id, device=device)
        s.refresh(device, with_for_update={"read": True})
        require(
            device.token_hash == request.state.credential_hash,
            "UNAUTHORIZED",
            "Device credential rotated",
            401,
        )
        require(
            device.enabled and device.revoked_at is None, "DEVICE_REVOKED", "Device revoked", 403
        )
        require(
            device.token_expires_at > db_now(s),
            "CREDENTIAL_EXPIRED",
            "Device credential expired",
            401,
        )
        return service.submit_proof(s, device, row, body, settings)

    @router.post("/api/v1/device/token/rotate")
    def rotate(
        body: RotateCredential,
        request: Request,
        s=Depends(db, scope="function"),
        device=Depends(device_auth),
    ):
        s.refresh(device, with_for_update=True)
        require(
            device.token_hash == request.state.credential_hash,
            "UNAUTHORIZED",
            "Device credential rotated",
            401,
        )
        require(
            device.enabled and device.revoked_at is None and device.token_expires_at > db_now(s),
            "DEVICE_REVOKED",
            "Device unavailable",
            403,
        )
        key = s.scalar(
            select(DeviceKey)
            .where(
                DeviceKey.id == body.key_id,
                DeviceKey.device_id == device.id,
                DeviceKey.capability == "approval",
                DeviceKey.enabled.is_(True),
                DeviceKey.revoked_at.is_(None),
            )
            .with_for_update(read=True)
        )
        require(key is not None, "INVALID_SIGNATURE", "Approval key unavailable")
        now = int(db_now(s).timestamp())
        try:
            p = verify(
                body.proof_jws,
                load_public(key.public_key_pem),
                "3a.credential.v1",
                issuer=str(device.id),
                audience=settings.server_issuer,
                now=now,
            )
        except (ValueError, jwt.PyJWTError, TypeError):
            raise APIError("INVALID_SIGNATURE", "Credential rotation proof invalid") from None
        require(
            p.get("operation") == "rotate_device_token"
            and p.get("token_hash") == device.token_hash
            and p.get("key_id") == str(key.id)
            and p["exp"] - p["iat"] <= 60,
            "INVALID_SIGNATURE",
            "Credential rotation binding mismatch",
        )
        from datetime import timedelta

        token = random_token()
        device.token_hash = digest(token)
        device.token_expires_at = db_now(s) + timedelta(days=settings.device_token_ttl_days)
        service.audit(s, "device.token_rotated", "device", device.id)
        return {
            "device_token": token,
            "device_token_expires_at": int(device.token_expires_at.timestamp()),
        }

    return router
