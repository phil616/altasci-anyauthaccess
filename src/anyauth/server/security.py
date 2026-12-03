"""Worker-shared rate limits and bounded, redacted ASGI request handling."""

import asyncio
import hashlib
import json
import logging
import re
import time
import uuid

import anyio
from sqlalchemy.dialects.postgresql import insert
from starlette.responses import JSONResponse

from anyauth.server.database import db_now
from anyauth.server.models import RateLimitBucket

logger = logging.getLogger("anyauth.http")


class RateLimiter:
    def __init__(self, sessions):
        self.sessions = sessions

    def allow(self, bucket, maximum):
        with self.sessions.begin() as s:
            window = int(db_now(s).timestamp()) // 60
            statement = insert(RateLimitBucket).values(bucket=bucket, window=window, count=1)
            statement = statement.on_conflict_do_update(
                index_elements=[RateLimitBucket.bucket, RateLimitBucket.window],
                set_={"count": RateLimitBucket.count + 1},
                where=RateLimitBucket.count < maximum,
            ).returning(RateLimitBucket.count)
            return s.scalar(statement) is not None


class SecurityMiddleware:
    def __init__(self, app, settings, limiter):
        self.app, self.settings, self.limiter = app, settings, limiter

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        started = time.monotonic()
        headers = dict(scope.get("headers", []))
        incoming_id = headers.get(b"x-request-id", b"").decode("ascii", errors="ignore")
        request_id = (
            incoming_id if re.fullmatch(r"[A-Za-z0-9_-]{8,64}", incoming_id) else uuid.uuid4().hex
        )
        scope.setdefault("state", {})["request_id"] = request_id
        status = 500

        async def secure_send(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                extra = [
                    (b"x-request-id", request_id.encode()),
                    (b"cache-control", b"no-store"),
                    (b"x-content-type-options", b"nosniff"),
                    (b"x-frame-options", b"DENY"),
                    (b"referrer-policy", b"no-referrer"),
                ]
                if self.settings.production:
                    extra.append(
                        (b"strict-transport-security", b"max-age=31536000; includeSubDomains")
                    )
                    extra.append(
                        (
                            b"content-security-policy",
                            b"default-src 'none'; frame-ancestors 'none'",
                        )
                    )
                names = {k for k, _ in extra}
                message["headers"] = [
                    (k, v) for k, v in message.get("headers", []) if k.lower() not in names
                ] + extra
            await send(message)

        async def reject(code, detail, http_status, extra=None):
            response = JSONResponse(
                {"error": {"code": code, "message": detail}, "request_id": request_id},
                status_code=http_status,
                headers=extra,
            )
            await response(scope, receive, secure_send)

        try:
            health = scope["path"] in ("/healthz", "/healthz/live", "/healthz/ready")
            length = headers.get(b"content-length")
            if length is not None:
                try:
                    size = int(length)
                    if size < 0:
                        raise ValueError
                except ValueError:
                    return await reject("INVALID_REQUEST", "Invalid Content-Length", 400)
                if size > self.settings.request_body_limit:
                    return await reject("PAYLOAD_TOO_LARGE", "Request body exceeds limit", 413)
            messages, size = [], 0
            try:
                async with asyncio.timeout(10):
                    while True:
                        message = await receive()
                        if message["type"] == "http.disconnect":
                            return
                        size += len(message.get("body", b""))
                        if size > self.settings.request_body_limit:
                            return await reject(
                                "PAYLOAD_TOO_LARGE", "Request body exceeds limit", 413
                            )
                        messages.append(message)
                        if not message.get("more_body", False):
                            break
            except TimeoutError:
                return await reject("REQUEST_TIMEOUT", "Request body timeout", 408)
            if not health:
                peer = (scope.get("client") or ("unknown", 0))[0]
                enrollment = scope["path"].startswith("/api/v1/enrollment/")
                category = "enrollment:" if enrollment else "api:"
                bucket = hashlib.sha256((category + peer).encode()).hexdigest()
                maximum = (
                    self.settings.enrollment_rate_limit_per_minute
                    if enrollment
                    else self.settings.rate_limit_per_minute
                )
                try:
                    allowed = await anyio.to_thread.run_sync(self.limiter.allow, bucket, maximum)
                except Exception:
                    return await reject(
                        "SERVICE_UNAVAILABLE", "Authorization storage unavailable", 503
                    )
                if not allowed:
                    return await reject(
                        "RATE_LIMITED", "Request rate limit exceeded", 429, {"Retry-After": "60"}
                    )

            async def replay_receive():
                return messages.pop(0) if messages else await receive()

            await self.app(scope, replay_receive, secure_send)
        finally:
            route = scope.get("route")
            path = getattr(route, "path", "/unmatched")
            logger.info(
                json.dumps(
                    {
                        "event": "http.request",
                        "request_id": request_id,
                        "method": scope["method"],
                        "route": path,
                        "status": status,
                        "duration_ms": round((time.monotonic() - started) * 1000),
                    }
                )
            )
