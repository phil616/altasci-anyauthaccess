from uuid import UUID

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select

from anyauth.protocol.levels import LEVEL_METHOD
from anyauth.protocol.models import (
    ConsumeRequest,
    CreateRequest,
)
from anyauth.server import service
from anyauth.server.models import Subject


def build_router(context):
    settings, db, client_auth, device_auth = context
    router = APIRouter()

    @router.get("/api/v1/client")
    def client_configuration(
        request: Request, s=Depends(db, scope="function"), client=Depends(client_auth)
    ):
        subjects = s.scalars(
            select(Subject)
            .where(
                Subject.id.in_([UUID(value) for value in client.allowed_subjects]), Subject.enabled
            )
            .order_by(Subject.username)
        )
        manifest = request.app.state.signing_keys.manifest()
        manifest["public_url"] = settings.public_url or str(request.base_url).rstrip("/")
        return {
            "client_id": str(client.id),
            "name": client.name,
            "expires_at": client.token_expires_at.isoformat(),
            "actions": client.allowed_actions,
            "action_requirements": client.action_requirements,
            "authentication_levels": [
                level for level, method in LEVEL_METHOD.items() if method in client.allowed_methods
            ],
            "subjects": [
                {
                    "id": str(subject.id),
                    "username": subject.username,
                    "display_name": subject.display_name,
                }
                for subject in subjects
            ],
            "trusted_keys": manifest,
        }

    @router.post("/api/v1/requests", status_code=201)
    def create(
        body: CreateRequest,
        request: Request,
        s=Depends(db, scope="function"),
        client=Depends(client_auth),
    ):
        return service.create_request(s, client, body, settings, request.app.state.signing_keys)

    @router.get("/api/v1/requests/{request_id}")
    def status(request_id: UUID, s=Depends(db, scope="function"), client=Depends(client_auth)):
        return service.status_result(s, service.request_for(s, request_id, client=client))

    @router.post("/api/v1/requests/{request_id}/cancel")
    def cancel(request_id: UUID, s=Depends(db, scope="function"), client=Depends(client_auth)):
        row = service.request_for(s, request_id, client=client)
        service.check_open(row, "pending")
        row.status = "cancelled"
        service.audit(s, "request.cancelled", "client", client.id, row.id)
        return {"request_id": str(row.id), "status": row.status}

    @router.post("/api/v1/requests/{request_id}/consume")
    def consume(
        request_id: UUID,
        body: ConsumeRequest,
        request: Request,
        s=Depends(db, scope="function"),
        client=Depends(client_auth),
    ):
        row = service.request_for(s, request_id, client=client)
        return service.consume(s, client, row, body, settings, request.app.state.signing_keys)

    return router
