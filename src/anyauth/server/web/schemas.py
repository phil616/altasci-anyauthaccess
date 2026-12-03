from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from anyauth.protocol.levels import AuthLevel


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class Login(Body):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=128, repr=False)


class Reauthenticate(Body):
    password: str = Field(min_length=1, max_length=128, repr=False)


class Enroll(Reauthenticate):
    emulator: bool = Field(default=False, strict=True)
    subject_id: UUID | None = None


class CreateUser(Reauthenticate):
    username: str = Field(pattern=r"^[a-z0-9][a-z0-9_.-]{2,63}$")
    display_name: str = Field(min_length=1, max_length=100)
    temporary_password: str = Field(min_length=15, max_length=128, repr=False)


class OpenAccount(Reauthenticate):
    temporary_password: str = Field(min_length=15, max_length=128, repr=False)


class ChangePassword(Body):
    current_password: str = Field(min_length=1, max_length=128, repr=False)
    new_password: str = Field(min_length=15, max_length=128, repr=False)


class UserState(Reauthenticate):
    enabled: bool = Field(strict=True)


class Application(Reauthenticate):
    name: str = Field(min_length=1, max_length=100)
    subject_ids: list[UUID] = Field(min_length=1, max_length=1000)
    actions: list[str] = Field(min_length=1, max_length=100)
    action_requirements: dict[str, AuthLevel] = Field(default_factory=dict, max_length=100)
