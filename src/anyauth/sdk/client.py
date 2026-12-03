"""Production HTTP integration: TLS, pinned signing keys and exact operation binding."""

import json
import ssl
import time
from urllib.parse import urlsplit
from uuid import UUID

import httpx
import jwt

from anyauth.protocol.crypto import (
    digest,
    load_public,
    public_hash,
    public_pem,
    random_token,
    verify,
)
from anyauth.protocol.levels import LEVEL_METHOD, LEVELS, METHOD_LEVEL


def canonical(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


class AccessSDK:
    def __init__(
        self,
        url,
        client_id,
        token,
        server_public_key,
        issuer="anyauth",
        transport=None,
        *,
        allow_insecure=False,
        default_assurance="device_key",
        timeout=10,
        ca_bundle=None,
    ):
        parsed = urlsplit(url)
        if parsed.scheme != "https" and not allow_insecure:
            raise ValueError("Production SDK requires HTTPS")
        if (
            parsed.scheme not in ("https", "http")
            or not parsed.hostname
            or parsed.username
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("Invalid authorization server URL")
        if parsed.path not in ("", "/"):
            raise ValueError("Authorization server URL must be an origin")
        if default_assurance != "device_key" and not allow_insecure:
            raise ValueError("Simulated assurance is forbidden in production SDK")
        UUID(client_id)
        self.url, self.client_id, self.token = url.rstrip("/"), client_id, token
        supplied = (
            {public_hash(server_public_key): server_public_key}
            if isinstance(server_public_key, str)
            else server_public_key
        )
        self.public_keys = {kid: load_public(pem) for kid, pem in supplied.items()}
        if not self.public_keys or any(
            public_hash(public_pem(key)) != kid for kid, key in self.public_keys.items()
        ):
            raise ValueError("Invalid pinned key identifiers")
        self.public_key = next(iter(self.public_keys.values()))
        self.issuer, self.transport = issuer, transport
        self.tls_verification = ssl.create_default_context(cafile=ca_bundle) if ca_bundle else True
        self.allow_insecure, self.default_assurance, self.timeout = (
            allow_insecure,
            default_assurance,
            timeout,
        )

    def call(self, method, path, **kwargs):
        with httpx.Client(
            base_url=self.url,
            timeout=self.timeout,
            transport=self.transport,
            trust_env=False,
            follow_redirects=False,
            verify=self.tls_verification,
            headers={"Authorization": "Bearer " + self.token},
        ) as client:
            response = client.request(method, path, **kwargs)
        response.raise_for_status()
        return response.json()

    def _verify(self, token, typ, **kwargs):
        header = jwt.get_unverified_header(token)
        kid = header.get("kid")
        if kid not in self.public_keys:
            # Explicit local compatibility mode may accept a single pinned key without kid.
            if self.allow_insecure and kid is None and len(self.public_keys) == 1:
                key = self.public_key
            else:
                raise ValueError("Unknown authorization signing key")
        else:
            key = self.public_keys[kid]
        return verify(token, key, typ, issuer=self.issuer, **kwargs)

    def validate_saved(self, saved):
        p = self._verify(saved["request_jws"], "3a.request.v1")
        original = saved["original"]
        expected = {k: v for k, v in original.items() if k != "expires_in"}
        expected.update(request_id=saved["request_id"], client_id=self.client_id)
        actual = {k: p.get(k) for k in expected}
        if (
            canonical(actual) != canonical(expected)
            or digest(saved["request_jws"]) != saved["request_hash"]
        ):
            raise ValueError("Saved request does not match original business parameters")
        return p

    def create(
        self,
        subject_id,
        action,
        method="approval",
        title="",
        context=None,
        description="",
        expires_in=120,
        *,
        required_assurance=None,
        client_nonce=None,
        required_level=None,
        req=None,
    ):
        UUID(subject_id)
        assurance = required_assurance or self.default_assurance
        if assurance != "device_key" and not self.allow_insecure:
            raise ValueError("Simulated assurance is forbidden in production SDK")
        if req is not None and required_level is not None and req != required_level:
            raise ValueError("req and required_level must match")
        level = req or required_level or METHOD_LEVEL.get(method, "confirm")
        if level not in LEVELS:
            raise ValueError("Unknown authentication level")
        if method in METHOD_LEVEL:
            if method != "approval" and method != LEVEL_METHOD[level]:
                raise ValueError("Authentication method and level do not match")
            method = LEVEL_METHOD[level]
        original = {
            "subject_id": subject_id,
            "action": action,
            "required_method": method,
            "required_level": level,
            "required_assurance": assurance,
            "title": title or action,
            "description": description,
            "context": context or {},
            "client_nonce": client_nonce or random_token(),
            "expires_in": expires_in,
        }
        result = self.call("POST", "/api/v1/requests", json=original)
        p = self._verify(result["request_jws"], "3a.request.v1")
        expected = {k: v for k, v in original.items() if k != "expires_in"}
        expected.update(
            request_id=result["request_id"],
            client_id=self.client_id,
            binding_code=result["binding_code"],
        )
        if canonical({k: p.get(k) for k in expected}) != canonical(expected):
            raise ValueError("Server request does not match original business parameters")
        UUID(result["request_id"])
        if digest(result["request_jws"]) != result["request_hash"]:
            raise ValueError("Server request hash mismatch")
        if p["exp"] - p["iat"] > expires_in:
            raise ValueError("Server request validity exceeds requested window")
        return {**result, "original": original, "signed_payload": p}

    def status(self, request_id):
        UUID(request_id)
        return self.call("GET", f"/api/v1/requests/{request_id}")

    def cancel(self, request_id):
        UUID(request_id)
        return self.call("POST", f"/api/v1/requests/{request_id}/cancel")

    def consume(self, saved):
        self.validate_saved(saved)
        return self.call(
            "POST",
            f"/api/v1/requests/{UUID(saved['request_id'])}/consume",
            json={
                "request_hash": saved["request_hash"],
                "client_nonce": saved["original"]["client_nonce"],
            },
        )

    def verify_grant(self, token, saved):
        request_payload = self.validate_saved(saved)
        p = self._verify(token, "3a.grant.v1", audience=self.client_id)
        original = saved["original"]
        expected = {
            "sub": original["subject_id"],
            "request_id": saved["request_id"],
            "request_hash": saved["request_hash"],
            "client_nonce": original["client_nonce"],
            "action": original["action"],
            "method": original["required_method"],
            "assurance": original["required_assurance"],
        }
        if any(p.get(k) != v for k, v in expected.items()):
            raise ValueError("Grant does not match original business operation")
        if p.get("auth_level", "confirm") != original.get("required_level", "confirm"):
            raise ValueError("Grant authentication level does not match the original operation")
        UUID(p["jti"])
        UUID(p["device_id"])
        if p["exp"] > request_payload["exp"] or p["exp"] - p["iat"] > 60:
            raise ValueError("Grant validity exceeds permitted window")
        if p["iat"] < request_payload["iat"] or p["iat"] > int(time.time()):
            raise ValueError("Invalid grant issue time")
        return p
