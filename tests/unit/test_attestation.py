import uuid
from types import SimpleNamespace

import pytest

from anyauth.protocol.crypto import generate_key, public_pem
from anyauth.protocol.models import EnrollmentKey
from anyauth.server.attestation import check_registered_key_policy, verify_attestation
from anyauth.server.errors import APIError
from tests.attestation import certificate_chain, trust_settings


@pytest.fixture
def material(tmp_path):
    settings = SimpleNamespace(
        production=True,
        android_require_key_attestation=True,
        android_attestation_roots_dir=None,
    )
    authority = trust_settings(settings, tmp_path)
    enrollment = SimpleNamespace(id=uuid.uuid4(), challenge="one-time-registration-challenge")
    return settings, authority, enrollment


@pytest.mark.parametrize("capability", ["password", "biometric"])
def test_attested_key_binds_challenge_public_key_and_exclusive_per_operation_auth(
    material, capability
):
    settings, authority, enrollment = material
    private = generate_key()
    key = EnrollmentKey(
        capability=capability,
        public_key_pem=public_pem(private),
        proof_jws="test",
        attestation_chain=certificate_chain(private, capability, enrollment, authority),
    )
    result = verify_attestation(key, enrollment, settings)
    assert result["verified"] and result["security"] == "tee"
    assert result["level"] == ("password" if capability == "password" else "bio")


@pytest.mark.parametrize(
    "changes",
    [
        {"auth_type": 3},
        {"auth_type": 1},
        {"timeout": 30},
        {"no_auth": True},
        {"security": "software"},
        {"challenge": b"old-challenge"},
    ],
)
def test_elevated_registration_rejects_weak_or_misbound_attestation(material, changes):
    settings, authority, enrollment = material
    private = generate_key()
    key = EnrollmentKey(
        capability="biometric",
        public_key_pem=public_pem(private),
        proof_jws="test",
        attestation_chain=certificate_chain(private, "biometric", enrollment, authority, **changes),
    )
    with pytest.raises(APIError, match="attestation failed"):
        verify_attestation(key, enrollment, settings)


def test_strict_policy_rejects_unattested_keys(material):
    settings, _, enrollment = material
    key = EnrollmentKey(
        capability="biometric", public_key_pem=public_pem(generate_key()), proof_jws="test"
    )
    with pytest.raises(APIError):
        verify_attestation(key, enrollment, settings)
    with pytest.raises(APIError):
        check_registered_key_policy({"verified": False, "level": "bio"}, settings)


def test_attestation_for_another_public_key_is_rejected(material):
    settings, authority, enrollment = material
    key = EnrollmentKey(
        capability="biometric",
        public_key_pem=public_pem(generate_key()),
        proof_jws="test",
        attestation_chain=certificate_chain(generate_key(), "biometric", enrollment, authority),
    )
    with pytest.raises(APIError):
        verify_attestation(key, enrollment, settings)


@pytest.mark.parametrize("capability,level", [("password", "password"), ("biometric", "bio")])
def test_default_local_policy_needs_no_chain_or_certificate_status(material, capability, level):
    settings, _, enrollment = material
    settings.android_require_key_attestation = False
    key = EnrollmentKey(
        capability=capability, public_key_pem=public_pem(generate_key()), proof_jws="test"
    )
    metadata = verify_attestation(key, enrollment, settings)
    assert metadata == {"verified": False, "policy": "device_signature", "level": level}
    check_registered_key_policy(metadata, settings)
