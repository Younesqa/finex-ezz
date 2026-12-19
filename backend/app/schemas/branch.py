import re
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


_EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class BranchCreate(BaseModel):
    branch_name: str = Field(min_length=1, max_length=100)
    location: str = Field(min_length=1, max_length=255)
    phone: str = Field(min_length=1, max_length=20)
    email: str | None = Field(default=None, max_length=254)
    is_active: bool = True

    model_config = ConfigDict(extra="forbid")

    @field_validator("branch_name", "location", "phone")
    @classmethod
    def trim_required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("This field is required")
        return value

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        value = value.strip()
        if not _EMAIL_PATTERN.fullmatch(value):
            raise ValueError("Invalid email address")
        return value


class BranchUpdate(BaseModel):
    branch_name: str | None = Field(default=None, min_length=1, max_length=100)
    location: str | None = Field(default=None, min_length=1, max_length=255)
    phone: str | None = Field(default=None, min_length=1, max_length=20)
    email: str | None = Field(default=None, max_length=254)

    model_config = ConfigDict(extra="forbid")

    @field_validator("branch_name", "location", "phone")
    @classmethod
    def trim_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("This field cannot be empty")
        return value

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        value = value.strip()
        if not _EMAIL_PATTERN.fullmatch(value):
            raise ValueError("Invalid email address")
        return value

    @model_validator(mode="after")
    def validate_changes(self):
        if not self.model_fields_set:
            raise ValueError("At least one branch field must be provided")
        for field in ("branch_name", "location", "phone"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class BranchStatusUpdate(BaseModel):
    is_active: bool


class BranchResponse(BaseModel):
    branch_id: int
    branch_name: str
    location: str | None
    phone: str | None
    email: str | None
    is_active: bool
    created_at: datetime
    created_by_user_id: int | None
    created_by_name: str | None
    created_by_username: str | None

