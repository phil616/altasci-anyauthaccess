# Build with BuildKit: docker build -t anyauth:1.0.0 .
# Keep build and runtime on the same Python/OS image for virtualenv compatibility.
FROM python:3.13-slim-bookworm@sha256:f0fa218d5b06f9b9235024fa061cde2cb141f726de52134471053d2d9b5324a3 AS build

WORKDIR /app
ENV UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_COMPILE_BYTECODE=1

RUN python -m pip install --no-cache-dir uv==0.10.12

# Cache third-party dependencies separately from changes to application source.
COPY pyproject.toml uv.lock README.md LICENSE NOTICE ./
COPY LICENSES ./LICENSES
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-install-project

# Package only the backend, SDK, trust roots and Alembic migrations.
COPY src ./src
COPY migrations ./migrations
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-editable \
    && chmod -R a+rX,go-w /app/.venv

FROM python:3.13-slim-bookworm@sha256:f0fa218d5b06f9b9235024fa061cde2cb141f726de52134471053d2d9b5324a3 AS runtime

LABEL org.opencontainers.image.title="AnyAuth" \
      org.opencontainers.image.description="AnyAuth backend API and Android device approval service" \
      org.opencontainers.image.licenses="AGPL-3.0-or-later" \
      org.opencontainers.image.source="https://github.com/phil616/altasci-anyauthaccess" \
      org.opencontainers.image.authors="@phil616 <omendecat@gmail.com>"

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    APP_ENV=production

WORKDIR /app
RUN groupadd --gid 10001 anyauth \
    && useradd --uid 10001 --gid anyauth --no-create-home --home-dir /nonexistent anyauth

# Code is owned by root; the service account can read and execute, but not modify it.
COPY --from=build /app/.venv /app/.venv
COPY LICENSE NOTICE /usr/share/licenses/anyauth/
COPY LICENSES/ /usr/share/licenses/anyauth/LICENSES/
USER 10001:10001

EXPOSE 8000
STOPSIGNAL SIGTERM
HEALTHCHECK --interval=10s --timeout=5s --start-period=15s --retries=5 \
    CMD ["python", "-m", "anyauth.server.healthcheck"]

# Each worker checks/upgrades the schema before serving; PostgreSQL serializes migrations.
# AUTO_MIGRATE=false retains the explicitly managed operator-CLI workflow.
CMD ["uvicorn", "anyauth.server.asgi:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2", "--limit-concurrency", "100", "--timeout-keep-alive", "5", "--timeout-graceful-shutdown", "20", "--no-access-log", "--log-level", "warning"]
