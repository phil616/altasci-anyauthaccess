"""Pinned key identifiers, persistent signing identity, and staged public key rotation."""

import fcntl
import os
import stat

from anyauth.protocol.crypto import (
    generate_key,
    load_key,
    load_public,
    public_hash,
    public_pem,
    save_key,
    secure_write,
    sign,
    verify,
)


class SigningKeys:
    def __init__(self, settings):
        path = settings.server_private_key
        if not path.is_file():
            raise ValueError("Signing key missing; run 'anyauth keys-init' before startup")
        mode = stat.S_IMODE(path.stat().st_mode)
        if settings.production and (mode & 0o077):
            raise ValueError("Signing private key must have owner-only permissions")
        password = (
            settings.server_private_key_password.encode()
            if settings.server_private_key_password
            else None
        )
        self.private_key = load_key(path, password=password)
        pem = public_pem(self.private_key)
        self.kid = public_hash(pem)
        self.public_keys = {self.kid: pem}
        if settings.server_public_key.exists() and settings.server_public_key.read_text() != pem:
            raise ValueError("Configured signing public/private keys do not match")
        if settings.verification_keys_dir:
            for public_file in sorted(settings.verification_keys_dir.glob("*.pem")):
                value = public_file.read_text()
                load_public(value)
                self.public_keys[public_hash(value)] = value
        if len(self.public_keys) > 16:
            raise ValueError(
                "Retire unused verification keys; at most 16 signing pins are supported"
            )
        self.issuer = settings.server_issuer
        self.public_url = settings.public_url

    def sign(self, payload):
        return sign(payload, self.private_key, kid=self.kid)

    def verify(self, token, typ, **kwargs):
        import jwt

        header = jwt.get_unverified_header(token)
        kid = header.get("kid")
        if kid not in self.public_keys:
            raise ValueError("Unknown server signing key")
        return verify(token, load_public(self.public_keys[kid]), typ, issuer=self.issuer, **kwargs)

    def manifest(self):
        return {
            "issuer": self.issuer,
            "public_url": self.public_url,
            "keys": [{"kid": kid, "public_key_pem": pem} for kid, pem in self.public_keys.items()],
        }


def initialize_keys(settings):
    private = settings.server_private_key
    private.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    descriptor = os.open(str(private) + ".lock", os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(descriptor, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return _initialize_keys_locked(settings)


def _initialize_keys_locked(settings):
    private, public = settings.server_private_key, settings.server_public_key
    if not private.exists():
        if public.exists():
            raise ValueError("Public key exists without private key; refusing identity replacement")
        password = (
            settings.server_private_key_password.encode()
            if settings.server_private_key_password
            else None
        )
        save_key(private, generate_key(), password=password)
    password = (
        settings.server_private_key_password.encode()
        if settings.server_private_key_password
        else None
    )
    key = load_key(private, password=password)
    pem = public_pem(key)
    if public.exists() and public.read_text() != pem:
        raise ValueError("Public/private keys do not match")
    if not public.exists():
        secure_write(public, pem)
    return {"kid": public_hash(pem), "public_key": str(public)}
