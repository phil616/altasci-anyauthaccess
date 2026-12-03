"""Transactional protocol operations. Call inside one Session transaction."""

from anyauth.server.models import (
    AuditLog,
)


def audit(s, event, actor_type, actor_id=None, request_id=None, **details):
    s.add(
        AuditLog(
            event_type=event,
            actor_type=actor_type,
            actor_id=str(actor_id) if actor_id else None,
            request_id=request_id,
            details=details,
        )
    )
