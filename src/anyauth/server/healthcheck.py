"""Container readiness probe: local HTTP, explicit Host, no environment proxy or secrets."""

import json
import os
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener


def ready(port=8000):
    try:
        public_url = os.environ.get("PUBLIC_URL", "")
        if public_url:
            host = urlsplit(public_url).netloc
        else:
            hosts = json.loads(os.environ.get("ALLOWED_HOSTS", '["localhost"]'))
            host = next(
                value for value in hosts if isinstance(value, str) and value and "*" not in value
            )
        if not host or "\r" in host or "\n" in host:
            return False
        request = Request(f"http://127.0.0.1:{port}/healthz/ready", headers={"Host": host})
        # Readiness must reach the local worker even when the host sets HTTP_PROXY.
        with build_opener(ProxyHandler({})).open(request, timeout=3) as response:
            return response.status == 200 and json.loads(response.read(4096)).get("status") == "ok"
    except (OSError, URLError, ValueError, TypeError, AttributeError, StopIteration):
        return False


if __name__ == "__main__":
    raise SystemExit(0 if ready() else 1)
