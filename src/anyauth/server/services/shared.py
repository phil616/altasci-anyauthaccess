"""Transactional protocol operations. Call inside one Session transaction."""

from sqlalchemy import func, select

from anyauth.server.database import db_now
from anyauth.server.errors import APIError, require
from anyauth.server.models import (
    AuthorizationRequest,
    Device,
    DeviceKey,
    Subject,
)

from .audit import audit


def check_subject(s, subject_id):
    subject = s.get(Subject, subject_id, with_for_update={"read": True})
    require(subject and subject.enabled, "SUBJECT_NOT_FOUND", "Subject unavailable", 404)
    return subject


def expire(s, row):
    if row.status in ("pending", "approved") and row.expires_at <= db_now(s):
        row.status = "expired"
        audit(s, "request.expired", "server", request_id=row.id)
    return row


def request_for(s, request_id, *, client=None, device=None):
    conditions = [AuthorizationRequest.id == request_id]
    if client:
        conditions.append(AuthorizationRequest.client_id == client.id)
    if device:
        conditions.append(AuthorizationRequest.subject_id == device.subject_id)
    row = s.scalar(select(AuthorizationRequest).where(*conditions).with_for_update())
    require(row is not None, "REQUEST_NOT_FOUND", "Request not found", 404)
    return expire(s, row)


def check_open(row, expected):
    if row.status == "expired":
        raise APIError("REQUEST_EXPIRED", "Request expired", 410, request_id=row.id)
    require(row.status != "consumed", "GRANT_ALREADY_CONSUMED", "Grant already consumed", 409)
    require(row.status == expected, "REQUEST_ALREADY_PROCESSED", "Request is not " + expected, 409)


def available_keys(s, subject_id, method, assurance):
    return s.scalar(
        select(DeviceKey.id)
        .join(Device)
        .where(
            Device.subject_id == subject_id,
            Device.enabled.is_(True),
            Device.revoked_at.is_(None),
            DeviceKey.enabled.is_(True),
            DeviceKey.revoked_at.is_(None),
            DeviceKey.capability == method,
            DeviceKey.assurance == assurance,
            Device.token_expires_at > func.clock_timestamp(),
        )
    )
