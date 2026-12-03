"""Shared cryptography only. Never shares private keys between processes."""

import base64
import hashlib
import os
import secrets
import tempfile
import time
from pathlib import Path

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def digest(data: str | bytes) -> str:
    return b64(hashlib.sha256(data.encode("ascii") if isinstance(data, str) else data).digest())


def random_token() -> str:
    return secrets.token_urlsafe(32)


def generate_key() -> ec.EllipticCurvePrivateKey:
    return ec.generate_private_key(ec.SECP256R1())


def public_pem(key) -> str:
    if isinstance(key, ec.EllipticCurvePrivateKey):
        key = key.public_key()
    return key.public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ).decode()


def load_public(pem: str):
    key = serialization.load_pem_public_key(pem.encode())
    if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256R1):
        raise ValueError("Only ECDSA P-256 keys are supported")
    return key


def public_hash(pem: str) -> str:
    return digest(
        load_public(pem).public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )
    )


def secure_write(path: Path, content: str | bytes):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".anyauth-")
    try:
        with os.fdopen(fd, "wb") as f:
            os.fchmod(f.fileno(), 0o600)
            f.write(content.encode() if isinstance(content, str) else content)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def save_key(path: Path, key, *, password: bytes | None = None):
    secure_write(
        path,
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            (
                serialization.BestAvailableEncryption(password)
                if password
                else serialization.NoEncryption()
            ),
        ),
    )


def load_key(path: Path, *, password: bytes | None = None):
    key = serialization.load_pem_private_key(path.read_bytes(), password=password)
    if not isinstance(key, ec.EllipticCurvePrivateKey) or not isinstance(key.curve, ec.SECP256R1):
        raise ValueError("Only ECDSA P-256 keys are supported")
    return key


def sign(payload: dict, key, *, kid: str | None = None) -> str:
    return jwt.encode(payload, key, algorithm="ES256", headers={"kid": kid} if kid else None)


def verify(token: str, key, typ: str, *, issuer=None, audience=None, now=None) -> dict:
    """With database time, verify times ourselves; all signatures still use PyJWT."""
    timed = typ != "3a.enrollment.v1"
    options = {
        "require": ["typ"] + (["iat", "exp"] if timed else []),
        "verify_aud": audience is not None,
        "strict_aud": True,
        "verify_iat": False,
        "verify_exp": False,
        "verify_nbf": False,
    }
    header = jwt.get_unverified_header(token)
    if any(name in header for name in ("jku", "jwk", "x5u", "crit")):
        raise ValueError("Untrusted key sources and critical header extensions are not supported")
    payload = jwt.decode(
        token, key, algorithms=["ES256"], issuer=issuer, audience=audience, options=options
    )
    if payload.get("typ") != typ:
        raise ValueError("Wrong message type")
    if timed:
        if type(payload["iat"]) is not int or type(payload["exp"]) is not int:
            raise ValueError("Times must be integer seconds")
        if payload["exp"] <= payload["iat"]:
            raise ValueError("Invalid validity period")
        now = int(time.time()) if now is None else now
        if not (payload["iat"] <= now + 5 and now < payload["exp"]) or (
            "nbf" in payload and (type(payload["nbf"]) is not int or payload["nbf"] > now)
        ):
            raise ValueError("Message expired or issued in the future")
    return payload
