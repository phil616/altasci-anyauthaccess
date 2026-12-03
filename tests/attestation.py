"""Isolated test CA and realistic Android key authorization extensions, never production roots."""

import base64
from datetime import UTC, datetime, timedelta

from asn1crypto import core, parser
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.x509.oid import NameOID

from anyauth.protocol.crypto import generate_key
from anyauth.server.attestation import (
    ATTESTATION_OID,
    KeyDescription,
    RootOfTrust,
    attestation_challenge,
)


def trust_settings(settings, path):
    root_key = generate_key()
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Isolated test attestation CA")])
    now = datetime.now(UTC)
    root = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(root_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .sign(root_key, hashes.SHA256())
    )
    directory = path / "attestation-roots"
    directory.mkdir()
    (directory / "test-root.pem").write_bytes(root.public_bytes(serialization.Encoding.PEM))
    settings.android_attestation_roots_dir = directory
    settings.android_require_key_attestation = True
    return root_key, root


def certificate_chain(
    private,
    capability,
    enrollment,
    authority,
    *,
    auth_type=None,
    timeout=0,
    no_auth=False,
    security="tee",
    challenge=None,
):
    auth_type = auth_type if auth_type is not None else (1 if capability == "password" else 2)
    boot = RootOfTrust(
        {
            "boot_key": b"test-boot-key",
            "locked": True,
            "state": "verified",
            "boot_hash": b"test-boot-hash",
        }
    )
    tags = [
        core.Integer(auth_type, explicit=504).dump(),
        core.Integer(timeout, explicit=505).dump(),
        boot.retag({"explicit": 704}).dump(),
    ]
    if no_auth:
        tags.insert(0, core.Null(explicit=503).dump())
    # SequenceOf handles DER framing; the authorization tags remain explicit/context-specific.
    hardware = core.Sequence.load(parser.emit(0, 1, 16, b"".join(tags)))
    description = KeyDescription(
        {
            "version": 300,
            "security": security,
            "keymaster_version": 300,
            "keymaster_security": security,
            "challenge": challenge or attestation_challenge(enrollment, capability),
            "unique_id": b"",
            "software": core.Sequence.load(b"\x30\x00"),
            "hardware": hardware,
        }
    )
    root_key, root = authority
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Android Keystore Key")]))
        .issuer_name(root.subject)
        .public_key(private.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(hours=1))
        .add_extension(
            x509.UnrecognizedExtension(ATTESTATION_OID, description.dump()), critical=False
        )
        .sign(root_key, hashes.SHA256())
    )
    return [
        base64.b64encode(value.public_bytes(serialization.Encoding.DER)).decode()
        for value in (cert, root)
    ]
