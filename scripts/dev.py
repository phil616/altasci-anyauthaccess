"""Start the API locally. Real Android enrollment is configured by the operator CLI."""

import os
import sys

if __name__ == "__main__":
    os.environ.setdefault("APP_ENV", "development")
    os.execv(
        sys.executable,
        [
            sys.executable,
            "-m",
            "uvicorn",
            "anyauth.server.asgi:app",
            "--host",
            "127.0.0.1",
            "--port",
            "8000",
            "--no-access-log",
        ],
    )
