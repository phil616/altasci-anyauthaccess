import json
from typing import Literal
from uuid import UUID

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator, model_validator

from anyauth.protocol.levels import LEVEL_METHOD, METHOD_LEVEL, AuthLevel

Method = Literal[
    "approval", "password", "biometric", "password_mock", "fingerprint_mock", "iris_mock"
]
# Historical fixtures explicitly use only their original simulated capabilities.
METHODS = ("approval", "password_mock", "fingerprint_mock", "iris_mock")


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EnrollmentChallenge(StrictModel):
    enrollment_token: str = Field(min_length=32, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")


class EnrollmentKey(StrictModel):
    capability: Method
    public_key_pem: str = Field(max_length=2048)
    proof_jws: str = Field(max_length=8192)
    attestation_chain: list[str] = Field(default_factory=list, max_length=8)


class EnrollmentComplete(EnrollmentChallenge):
    device_name: str = Field(min_length=1, max_length=200)
    platform: Literal["android", "python-simulator"] = "python-simulator"
    keys: list[EnrollmentKey] = Field(min_length=1, max_length=6)


class CreateRequest(StrictModel):
    subject_id: UUID
    action: str = Field(min_length=1, max_length=100)
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    required_method: Method = "approval"
    required_level: AuthLevel = Field(
        default="confirm", validation_alias=AliasChoices("required_level", "req")
    )
    required_assurance: Literal["device_key", "simulated"] = "device_key"
    context: dict = Field(default_factory=dict)
    client_nonce: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")
    expires_in: int = Field(default=120, ge=1, le=300)

    @model_validator(mode="after")
    def normalize_level(self):
        if "required_level" not in self.model_fields_set:
            self.required_level = METHOD_LEVEL.get(self.required_method, "confirm")
        if self.required_method in METHOD_LEVEL:
            if (
                "required_method" in self.model_fields_set
                and self.required_method != LEVEL_METHOD[self.required_level]
            ):
                raise ValueError("Authentication method and required level do not match")
            self.required_method = LEVEL_METHOD[self.required_level]
        elif self.required_level != "confirm":
            raise ValueError("Simulated methods cannot satisfy production authentication levels")
        return self

    @field_validator("context")
    @classmethod
    def validate_context(cls, value):
        encoded = json.dumps(value, ensure_ascii=False, allow_nan=False).encode()
        if len(encoded) > 16384:
            raise ValueError("Context too large")
        return value


class DeviceProof(StrictModel):
    key_id: UUID
    proof_jws: str = Field(max_length=16384)


class ConsumeRequest(StrictModel):
    request_hash: str = Field(max_length=100)
    client_nonce: str = Field(max_length=100)


class RotateCredential(StrictModel):
    key_id: UUID
    proof_jws: str = Field(max_length=8192)
