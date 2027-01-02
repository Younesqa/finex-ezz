from datetime import datetime, time, timezone
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)


AttendanceStatus = Literal["open", "closed", "needs_review"]


class AttendanceScan(BaseModel):
    qr_payload: str = Field(min_length=1, max_length=256)
    # Made once per scan by the app and repeated when the same request is retried.
    client_request_id: UUID

    model_config = ConfigDict(extra="forbid")


def _meaningful_reason(value: str | None) -> str | None:
    if value is not None and (
        len("".join(value.split())) < 5 or not any(c.isalpha() for c in value)
    ):
        raise ValueError("The reason must be at least 5 characters of text")
    return value


class AttendanceApproval(BaseModel):
    """The first approval, or a change of approved hours. A change also needs the reason
    and the approved_at that the manager saw, so that nobody overwrites a newer one."""

    approved_hours: Decimal = Field(
        ge=0,
        max_digits=8,
        decimal_places=2,
    )
    reason: str | None = Field(default=None, max_length=500)
    expected_approved_at: AwareDatetime | None = None

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    _reason = field_validator("reason")(_meaningful_reason)


class AttendanceCorrection(BaseModel):
    """Only the times that change. The signed-in manager is the author."""

    checked_in_at: AwareDatetime | None = None
    checked_out_at: AwareDatetime | None = None
    reason: str = Field(max_length=500)

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @field_validator("checked_in_at", "checked_out_at")
    @classmethod
    def in_utc(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if not 2000 <= value.year < 9999:
            raise ValueError("The date is out of range")
        return value.astimezone(timezone.utc)

    _reason = field_validator("reason")(_meaningful_reason)

    @model_validator(mode="after")
    def some_time(self):
        if self.checked_in_at is None and self.checked_out_at is None:
            raise ValueError("checked_in_at or checked_out_at is required")
        return self


class AttendanceQrCode(BaseModel):
    qr_payload: str
    expires_at: datetime
    server_time: datetime


class DisplayDeviceCreate(BaseModel):
    device_name: str = Field(min_length=1, max_length=100)

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class DisplayDeviceResponse(BaseModel):
    device_id: int
    branch_id: int
    device_name: str
    created_by_user_id: int
    created_at: datetime
    revoked_at: datetime | None

    model_config = ConfigDict(from_attributes=True)


class DisplayDeviceCreated(DisplayDeviceResponse):
    display_token: str


class AttendanceResponse(BaseModel):
    attendance_id: int
    user_id: int
    employee_number: int
    employee_name: str
    branch_id: int
    checked_in_at: datetime
    checked_out_at: datetime | None
    status: AttendanceStatus
    approval_status: Literal["pending", "approved"]
    actual_hours: Decimal | None
    approved_hours: Decimal | None
    approved_by_user_id: int | None
    approved_at: datetime | None
    hourly_wage_ils: Decimal | None
    earned_ils: Decimal | None


class AttendanceScanResponse(BaseModel):
    event_type: Literal["check_in", "check_out"]
    occurred_at: datetime
    replayed: bool
    has_session_under_review: bool
    attendance: AttendanceResponse


class ClosingTime(BaseModel):
    """Of the working day in the branch, in the time of Hebron. Null: there is none."""

    closes_at: time | None

    model_config = ConfigDict(extra="forbid")

    @field_validator("closes_at")
    @classmethod
    def whole_minutes(cls, value: time | None) -> time | None:
        if value is not None and (value.second or value.microsecond or value.tzinfo):
            raise ValueError("Hours and minutes only")
        return value


class AttendanceStatusResponse(BaseModel):
    open_session: AttendanceResponse | None
    # When the open session ends by itself.
    ends_at: datetime | None
    has_session_under_review: bool
