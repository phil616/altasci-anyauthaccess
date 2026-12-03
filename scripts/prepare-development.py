"""Prepare local development only; preserve existing database credentials and volumes."""

import secrets
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy.engine import make_url

path = Path(".env")
if path.exists():
    values = dotenv_values(path)
    if values.get("APP_ENV") not in ("development", "test"):
        raise SystemExit("Existing .env is not a development profile; refusing to alter it")
    if not values.get("POSTGRES_PASSWORD"):
        password = make_url(values["DATABASE_URL"]).password
        if not password or "\n" in password or "'" in password:
            raise SystemExit("Set POSTGRES_PASSWORD explicitly for your existing local database")
        with path.open("a") as output:
            output.write(f"\nPOSTGRES_PASSWORD='{password}'\n")
    if not values.get("WEB_ORIGINS"):
        with path.open("a") as output:
            output.write('\nWEB_ORIGINS=\'["http://127.0.0.1:5173","http://localhost:5173"]\'\n')
else:
    password = secrets.token_urlsafe(32)
    path.write_text(f"""APP_ENV=development
POSTGRES_PORT=55432
POSTGRES_PASSWORD={password}
DATABASE_URL=postgresql+psycopg://3a:{password}@127.0.0.1:55432/3a
SERVER_ISSUER=anyauth
SERVER_PRIVATE_KEY=var/development/server-private.pem
SERVER_PUBLIC_KEY=var/development/server-public.pem
ENABLE_MOCK_AUTHENTICATION=false
WEB_ORIGINS='["http://127.0.0.1:5173","http://localhost:5173"]'
""")
path.chmod(0o600)
print("Local development configuration prepared; no users or clients seeded.")
