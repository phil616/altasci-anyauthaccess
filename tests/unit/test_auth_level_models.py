import uuid

import pytest
from pydantic import ValidationError

from anyauth.protocol.models import CreateRequest


def request(**changes):
    return CreateRequest(
        subject_id=uuid.uuid4(),
        action="note.delete",
        title="Delete note",
        client_nonce="x" * 43,
        **changes,
    )


@pytest.mark.parametrize(
    "level,method", [("confirm", "approval"), ("password", "password"), ("bio", "biometric")]
)
def test_request_grade_normalizes_method_and_alias(level, method):
    assert request(req=level).required_method == method
    assert request(required_method=method).required_level == level
    assert request(required_level=level, required_method=method).required_method == method


@pytest.mark.parametrize(
    "changes",
    [
        {"req": "bio", "required_method": "approval"},
        {"req": "bio", "required_method": "password"},
        {"req": "password", "required_method": "biometric"},
        {"req": "bio", "required_method": "fingerprint_mock"},
        {"req": "unknown"},
    ],
)
def test_conflicting_or_simulated_grade_is_rejected(changes):
    with pytest.raises(ValidationError):
        request(**changes)
