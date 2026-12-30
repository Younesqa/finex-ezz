from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


TransferRequestStatus = Literal[
    "pending", "approved", "rejected", "cancelled", "invalid"
]


class EmployeeTransferCreate(BaseModel):
    """The present branch and the requesting manager come from the database."""

    user_id: int = Field(gt=0, le=2**31 - 1)
    to_branch_id: int = Field(gt=0, le=2**31 - 1)
    reason: str = Field(max_length=500)

    model_config = ConfigDict(extra="forbid")

    @field_validator("reason")
    @classmethod
    def trim_reason(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 5:
            raise ValueError("A reason of at least 5 characters is required")
        return value


class EmployeeTransferResponse(BaseModel):
    """What both branches see. Of the employee only the number and the name."""

    request_id: int
    user_id: int
    employee_name: str
    from_branch_id: int
    from_branch_name: str
    to_branch_id: int
    to_branch_name: str
    reason: str
    requested_by_user_id: int
    requested_by_name: str
    created_at: datetime
    status: TransferRequestStatus
    decided_by_user_id: int | None
    decided_by_name: str | None
    decided_at: datetime | None
