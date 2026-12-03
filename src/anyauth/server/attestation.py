"""Verify Android per-operation authentication keys against explicit trust anchors.

Reference: developer.android.com/privacy-and-security/security-key-attestation.
Certificate parsing/signature verification uses cryptography; ASN.1 uses asn1crypto.
"""

import base64
from datetime import UTC, datetime
from pathlib import Path

from asn1crypto import core, parser
from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.x509.oid import ObjectIdentifier

from anyauth.protocol.crypto import load_public
from anyauth.protocol.levels import METHOD_LEVEL
from anyauth.server.errors import APIError, require

ATTESTATION_OID = ObjectIdentifier("1.3.6.1.4.1.11129.2.1.17")


class SecurityLevel(core.Enumerated):
    _map = {0: "software", 1: "tee", 2: "strongbox"}


class KeyDescription(core.Sequence):
    _fields = [
        ("version", core.Integer),
        ("security", SecurityLevel),
        ("keymaster_version", core.Integer),
        ("keymaster_security", SecurityLevel),
        ("challenge", core.OctetString),
        ("unique_id", core.OctetString),
        ("software", core.Sequence),
        ("hardware", core.Sequence),
    ]


class BootState(core.Enumerated):
    _map = {0: "verified", 1: "self_signed", 2: "unverified", 3: "failed"}


class RootOfTrust(core.Sequence):
    _fields = [
        ("boot_key", core.OctetString),
        ("locked", core.Boolean),
        ("state", BootState),
        ("boot_hash", core.OctetString, {"optional": True}),
    ]


def authorization_tags(sequence):
    remaining, fields = sequence.contents, {}
    while remaining:
        tag_class, method, tag, header, content, trailer = parser.parse(remaining)
        if tag_class != 2 or method != 1 or tag in fields or trailer:
            raise ValueError("Invalid attestation authorization encoding")
        fields[tag] = content
        remaining = remaining[len(header) + len(content) :]
    return fields


def integer(fields, tag, default=None):
    return core.Integer.load(fields[tag], strict=True).native if tag in fields else default


def attestation_challenge(enrollment, capability):
    return f"anyauth.enrollment.v2:{enrollment.id}:{enrollment.challenge}:{capability}".encode()


def check_registered_key_policy(metadata, settings):
    """Apply local enrollment policy without consulting an external authority."""
    require(
        metadata.get("level") in ("password", "bio"),
        "AUTH_LEVEL_MISMATCH",
        "Registered system authentication level required",
        403,
    )
    if settings.android_require_key_attestation:
        require(
            metadata.get("verified") is True,
            "ATTESTATION_REQUIRED",
            "Verified per-operation authentication key required by server policy",
            403,
        )


def verify_attestation(key, enrollment, settings):
    if key.capability not in ("password", "biometric"):
        return {}
    if not settings.android_require_key_attestation:
        # The default policy trusts the enrolled client's system authentication.
        # Signature/challenge verification happens before this function is called.
        # Do not label a key hardware-verified without inspecting an attestation.
        return {
            "verified": False,
            "policy": "device_signature",
            "level": METHOD_LEVEL[key.capability],
        }
    require(
        2 <= len(key.attestation_chain) <= 8,
        "ATTESTATION_REQUIRED",
        "Password and biometric keys require Android key attestation",
        400,
    )
    try:
        certificates = [
            x509.load_der_x509_certificate(base64.b64decode(value, validate=True))
            for value in key.attestation_chain
            if len(value) <= 16384
        ]
        if len(certificates) != len(key.attestation_chain):
            raise ValueError("Attestation certificate too large")
        now = datetime.now(UTC)
        for cert in certificates:
            if not cert.not_valid_before_utc <= now < cert.not_valid_after_utc:
                raise ValueError("Attestation certificate expired or not yet valid")
            if cert.signature_hash_algorithm and cert.signature_hash_algorithm.name in (
                "md5",
                "sha1",
            ):
                raise ValueError("Weak certificate signature")
        directory = settings.android_attestation_roots_dir or Path(__file__).parent / "trust"
        roots = [
            x509.load_pem_x509_certificate(path.read_bytes()) for path in directory.glob("*.pem")
        ]
        root = certificates[-1]
        if not any(
            root.fingerprint(hashes.SHA256()) == trusted.fingerprint(hashes.SHA256())
            for trusted in roots
        ):
            raise ValueError("Untrusted attestation root")
        root.verify_directly_issued_by(root)
        for index, (child, issuer) in enumerate(zip(certificates, certificates[1:])):
            child.verify_directly_issued_by(issuer)
            constraints = issuer.extensions.get_extension_for_class(x509.BasicConstraints).value
            if (
                not constraints.ca
                or constraints.path_length is not None
                and index > constraints.path_length
            ):
                raise ValueError("Invalid certificate authority path")
            try:
                if not issuer.extensions.get_extension_for_class(x509.KeyUsage).value.key_cert_sign:
                    raise ValueError("Issuer cannot sign certificates")
            except x509.ExtensionNotFound:
                pass
        # Reject attacker-added leaf certificates: the first extension nearest the
        # trusted root must attest the actual enrolled leaf key.
        attested = []
        for index in range(len(certificates) - 1, -1, -1):
            try:
                extension = certificates[index].extensions.get_extension_for_oid(ATTESTATION_OID)
                attested.append((index, extension.value.value))
            except x509.ExtensionNotFound:
                pass
        if len(attested) != 1 or attested[0][0] != 0:
            raise ValueError("Attestation does not certify the enrolled leaf")
        public = (
            certificates[0]
            .public_key()
            .public_bytes(
                serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
            )
        )
        expected = load_public(key.public_key_pem).public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        if public != expected:
            raise ValueError("Attested key mismatch")
        description = KeyDescription.load(attested[0][1], strict=True)
        if description["security"].native not in ("tee", "strongbox") or description[
            "keymaster_security"
        ].native not in ("tee", "strongbox"):
            raise ValueError("Hardware enforcement required")
        if description["challenge"].native != attestation_challenge(enrollment, key.capability):
            raise ValueError("Attestation challenge mismatch")
        hardware, software = (
            authorization_tags(description["hardware"]),
            authorization_tags(description["software"]),
        )
        if (
            503 in hardware
            or 503 in software
            or integer(hardware, 504) != (1 if key.capability == "password" else 2)
        ):
            raise ValueError("Key authentication type is not exclusively bound to requested level")
        if integer(hardware, 505, 0) != 0 or integer(software, 505, 0) != 0:
            raise ValueError("Per-operation authentication required")
        boot = RootOfTrust.load(hardware[704], strict=True)
        # Enumerated values are inspected as the integer encoded by ASN.1.
        if boot["locked"].native is not True or boot["state"].native != "verified":
            raise ValueError("Verified and locked Android boot required")
        result = {
            "verified": True,
            "level": METHOD_LEVEL[key.capability],
            "security": description["security"].native,
            "root_sha256": root.fingerprint(hashes.SHA256()).hex(),
            "serials": [format(cert.serial_number, "x") for cert in certificates],
        }
        return result
    except APIError:
        raise
    except (
        ValueError,
        TypeError,
        KeyError,
        InvalidSignature,
        UnsupportedAlgorithm,
        x509.ExtensionNotFound,
    ):
        raise APIError(
            "INVALID_ATTESTATION", "Android authentication key attestation failed", 400
        ) from None
