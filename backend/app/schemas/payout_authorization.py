from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


PayoutAuthorizationStatus = Literal[
    "pending", "approved", "rejected", "used", "expired", "invalid"
]


def _reason(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    if len(value) < 5:
        raise ValueError("A reason of at least 5 characters is required")
    return value


class PayoutAuthorizationCreate(BaseModel):
    """Both branches and the requester come from the database."""

    transfer_reference: str = Field(min_length=1, max_length=100)
    reason: str = Field(max_length=500)

    model_config = ConfigDict(extra="forbid")

    _trim_reason = field_validator("reason")(_reason)


class PayoutAuthorizationApproval(BaseModel):
    reason: str | None = Field(default=None, max_length=500)

    model_config = ConfigDict(extra="forbid")

    _trim_reason = field_validator("reason")(_reason)


class PayoutAuthorizationRejection(BaseModel):
    reason: str = Field(max_length=500)

    model_config = ConfigDict(extra="forbid")

    _trim_reason = field_validator("reason")(_reason)


class PayoutAuthorizationResponse(BaseModel):
    """What both branches see: nothing about the customer, beneficiary or amount."""

    authorization_id: int
    transaction_id: int
    transfer_reference: str
    receiving_branch_id: int
    receiving_branch_name: str
    payout_branch_id: int
    payout_branch_name: str
    status: PayoutAuthorizationStatus
    reason: str
    requested_by_user_id: int
    requested_by_name: str
    requested_at: datetime
    decided_by_user_id: int | None
    decided_by_name: str | None
    decided_at: datetime | None
    decision_reason: str | None
    expires_at: datetime | None
    used_at: datetime | None
    payout_entry_id: int | None
