from fastapi import APIRouter, Depends

from anyauth.protocol.models import (
    EnrollmentChallenge,
    EnrollmentComplete,
)
from anyauth.server import service


def build_router(context):
    settings, db, client_auth, device_auth = context
    router = APIRouter()

    @router.post("/api/v1/enrollment/challenge")
    def challenge(body: EnrollmentChallenge, s=Depends(db, scope="function")):
        e = service.check_enrollment(s, body.enrollment_token)
        return {
            "enrollment_id": str(e.id),
            "subject_id": str(e.subject_id),
            "challenge": e.challenge,
            "expires_at": int(e.expires_at.timestamp()),
            "authentication_levels": ["confirm", "password", "bio"],
            "attestation_required": settings.android_require_key_attestation,
            # Android 0.4.2 compatibility; no certificate status service is consulted.
            "attestation_status_available": True,
        }

    @router.post("/api/v1/enrollment/complete", status_code=201)
    def enroll(body: EnrollmentComplete, s=Depends(db, scope="function")):
        return service.complete_enrollment(s, body, settings)

    return router
