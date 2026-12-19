from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class AttendanceApproval(BaseModel):
    approved_hours: Decimal = Field(
        ge=0,
        max_digits=8,
        decimal_places=2,
    )

    model_config = ConfigDict(extra="forbid")


class AttendanceCheckIn(BaseModel):
    qr_payload: str = Field(min_length=1, max_length=256)

    model_config = ConfigDict(extra="forbid")


class AttendanceQrCodeRequest(BaseModel):
    branch_id: int = Field(gt=0)

    model_config = ConfigDict(extra="forbid")


class AttendanceQrCodeResponse(BaseModel):
    branch_id: int
    qr_payload: str
    expires_at: datetime


class AttendanceResponse(BaseModel):
    attendance_id: int
    user_id: int
    employee_number: int
    employee_name: str
    branch_id: int
    checked_in_at: datetime
    checked_out_at: datetime | None
    actual_hours: Decimal | None
    approved_hours: Decimal | None
    approved_by_user_id: int | None
    approved_at: datetime | None
    hourly_wage_ils: Decimal | None
    earned_ils: Decimal | None
