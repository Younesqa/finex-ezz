import json
from typing import Any

from pydantic import BaseModel, Field, model_validator


class PasswordResetSubmission(BaseModel):
    username: str = Field(min_length=1, max_length=100)


class ForcedPasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=12, max_length=128)

    @model_validator(mode="before")
    @classmethod
    def decode_json_object(cls, value: Any) -> Any:
        if not isinstance(value, str):
            return value
        try:
            decoded = json.loads(value)
        except json.JSONDecodeError:
            return value
        return decoded if isinstance(decoded, dict) else value
