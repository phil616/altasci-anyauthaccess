#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
npm --prefix web/console ci --ignore-scripts
uv sync --locked
uv run python scripts/prepare-development.py
docker compose up -d --wait postgres
uv run --env-file .env anyauth keys-init
uv run --env-file .env anyauth migrate
printf '\nAPI: uv run --env-file .env python scripts/dev.py\n'
printf 'Web: npm --prefix web/console run dev (http://127.0.0.1:5173)\n'
printf 'Create subjects, clients and enrollment tokens explicitly; see README.md.\n'
