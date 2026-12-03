import logging
from contextlib import asynccontextmanager
from functools import partial

import anyio
from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.exceptions import HTTPException
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from anyauth import __version__
from anyauth.protocol.crypto import digest
from anyauth.server import service
from anyauth.server.config import Settings
from anyauth.server.database import db_now, make_engine, session_factory
from anyauth.server.errors import APIError, require
from anyauth.server.keys import SigningKeys
from anyauth.server.models import AccessClient, AuthorizationRequest, Device
from anyauth.server.schema import (
    current_schema_versions,
    expected_schema_version,
    migrate_database,
)
from anyauth.server.security import RateLimiter, SecurityMiddleware


def create_app(settings=None):
    settings = settings or Settings()
    engine = make_engine(
        settings.database_url,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        statement_timeout_ms=settings.db_statement_timeout_ms,
        lock_timeout_ms=settings.db_lock_timeout_ms,
    )
    sessions = session_factory(engine)

    def schema_ready():
        with engine.connect() as connection:
            return current_schema_versions(connection) == (expected_schema_version(),)

    @asynccontextmanager
    async def lifespan(app):
        logger = logging.getLogger("anyauth")
        logger.setLevel(settings.log_level)
        if not any(getattr(handler, "anyauth_handler", False) for handler in logger.handlers):
            handler = logging.StreamHandler()
            handler.setFormatter(logging.Formatter("%(message)s"))
            handler.anyauth_handler = True
            logger.addHandler(handler)
        logger.propagate = False
        try:
            app.state.signing_keys = SigningKeys(settings)
            if settings.auto_migrate:
                await anyio.to_thread.run_sync(
                    partial(
                        migrate_database,
                        settings.database_url,
                        timeout_seconds=settings.migration_timeout_seconds,
                    )
                )
            if not await anyio.to_thread.run_sync(schema_ready):
                if settings.auto_migrate:
                    raise RuntimeError(
                        "Database revision changed during startup; use a matching application image"
                    )
                raise RuntimeError(
                    "Database migration required before startup; AUTO_MIGRATE is disabled. "
                    "Run anyauth migrate or enable AUTO_MIGRATE"
                )
            yield
        finally:
            engine.dispose()

    app = FastAPI(
        title="AnyAuth Authorization Service",
        version=__version__,
        contact={"name": "@phil616", "email": "omendecat@gmail.com"},
        license_info={
            "name": "GNU Affero General Public License v3.0 or later",
            "identifier": "AGPL-3.0-or-later",
        },
        lifespan=lifespan,
        docs_url=None if settings.production else "/docs",
        redoc_url=None if settings.production else "/redoc",
        openapi_url=None if settings.production else "/openapi.json",
        redirect_slashes=False,
    )
    app.state.sessions, app.state.settings = sessions, settings
    app.add_middleware(SecurityMiddleware, settings=settings, limiter=RateLimiter(sessions))
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.web_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT"],
        allow_headers=["Content-Type", "X-AnyAuth-Request", "X-CSRF-Token"],
        expose_headers=["X-Request-ID", "Retry-After"],
        max_age=600,
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts)
    security = HTTPBearer(auto_error=False)

    def db(request: Request):
        with sessions() as session:
            try:
                yield session
                session.commit()
            except APIError as exc:
                session.rollback()
                with sessions.begin() as audit_session:
                    if exc.request_id:
                        audit_session.execute(
                            update(AuthorizationRequest)
                            .where(
                                AuthorizationRequest.id == exc.request_id,
                                AuthorizationRequest.status.in_(["pending", "approved"]),
                                AuthorizationRequest.expires_at <= db_now(audit_session),
                            )
                            .values(status="expired")
                        )
                    service.audit(
                        audit_session,
                        "api.rejected",
                        getattr(request.state, "actor_type", "unknown"),
                        getattr(request.state, "actor_id", None),
                        request_id=exc.request_id,
                        code=exc.code,
                        correlation_id=request.state.request_id,
                    )
                raise
            except Exception:
                session.rollback()
                raise

    def credential(credentials: HTTPAuthorizationCredentials | None):
        require(credentials is not None, "UNAUTHORIZED", "Bearer credential required", 401)
        token = credentials.credentials
        require(
            token.isascii() and 32 <= len(token) <= 128,
            "UNAUTHORIZED",
            "Invalid credential format",
            401,
        )
        return digest(token)

    def client_auth(
        request: Request, s=Depends(db, scope="function"), credentials=Depends(security)
    ):
        # Serialize creation/quota checks without upgrading shared row locks.
        create = request.method == "POST" and request.url.path == "/api/v1/requests"
        row = s.scalar(
            select(AccessClient)
            .where(AccessClient.token_hash == credential(credentials))
            .with_for_update(read=not create)
        )
        require(row and row.enabled, "UNAUTHORIZED", "Invalid client credential", 401)
        require(
            row.token_expires_at and row.token_expires_at > db_now(s),
            "CREDENTIAL_EXPIRED",
            "Client credential expired",
            401,
        )
        request.state.actor_type, request.state.actor_id = "client", row.id
        return row

    def device_auth(
        request: Request, s=Depends(db, scope="function"), credentials=Depends(security)
    ):
        row = s.scalar(select(Device).where(Device.token_hash == credential(credentials)))
        require(row is not None, "UNAUTHORIZED", "Invalid device credential", 401)
        require(row.enabled and row.revoked_at is None, "DEVICE_REVOKED", "Device revoked", 403)
        require(
            row.token_expires_at and row.token_expires_at > db_now(s),
            "CREDENTIAL_EXPIRED",
            "Device credential expired",
            401,
        )
        require(
            not settings.production or row.platform == "android",
            "FORBIDDEN",
            "Device platform disabled in production",
            403,
        )
        service.check_subject(s, row.subject_id)
        request.state.actor_type, request.state.actor_id = "device", row.id
        request.state.credential_hash = row.token_hash
        return row

    @app.exception_handler(APIError)
    async def api_error(request, exc):
        return JSONResponse(
            {
                "error": {"code": exc.code, "message": exc.message},
                "request_id": request.state.request_id,
            },
            status_code=exc.status,
            headers={"WWW-Authenticate": "Bearer"} if exc.status == 401 else None,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        return JSONResponse(
            {"error": {"code": "INVALID_REQUEST", "message": "Invalid request data"}},
            status_code=422,
        )

    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        return JSONResponse(
            {"error": {"code": "HTTP_ERROR", "message": "Request could not be processed"}},
            status_code=exc.status_code,
        )

    @app.exception_handler(IntegrityError)
    async def conflict(request, exc):
        return JSONResponse(
            {"error": {"code": "CONFLICT", "message": "Duplicate protocol operation"}},
            status_code=409,
        )

    @app.exception_handler(SQLAlchemyError)
    async def storage_error(request, exc):
        return JSONResponse(
            {
                "error": {
                    "code": "SERVICE_UNAVAILABLE",
                    "message": "Authorization storage unavailable",
                }
            },
            status_code=503,
        )

    @app.exception_handler(Exception)
    async def unexpected_error(request, exc):
        logging.getLogger("anyauth").error(
            "request_failed request_id=%s error_type=%s",
            request.state.request_id,
            type(exc).__name__,
        )
        headers = {"Cache-Control": "no-store", "X-Request-ID": request.state.request_id}
        # ServerErrorMiddleware sits outside user middleware, including CORSMiddleware.
        origin = request.headers.get("origin")
        if origin in settings.web_origins:
            headers.update(
                {
                    "Access-Control-Allow-Origin": origin,
                    "Access-Control-Allow-Credentials": "true",
                    "Access-Control-Expose-Headers": "X-Request-ID, Retry-After",
                    "Vary": "Origin",
                }
            )
        return JSONResponse(
            {
                "error": {"code": "INTERNAL_ERROR", "message": "Request failed"},
                "request_id": request.state.request_id,
            },
            status_code=500,
            headers=headers,
        )

    @app.get("/healthz/live")
    def live():
        return {"status": "ok"}

    @app.get("/healthz")
    @app.get("/healthz/ready")
    def ready():
        if not schema_ready():
            raise APIError("SCHEMA_NOT_READY", "Database migration required", 503)
        return {"status": "ok"}

    from anyauth.server.routers import devices, enrollment, requests

    context = (settings, db, client_auth, device_auth)
    for module in (enrollment, requests, devices):
        app.include_router(module.build_router(context))
    from anyauth.server.web.routes import build_router as build_web_router

    app.include_router(build_web_router(settings, db, sessions))
    return app
