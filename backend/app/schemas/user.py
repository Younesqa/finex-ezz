import re
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.customer import CustomerDocumentExtractionRequest
from app.schemas.phone import MobilePhone


_USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9._-]{3,100}$")
_IDENTITY_PATTERN = re.compile(r"^[0-9]{9}$")
_ARABIC_PATTERN = re.compile(r"[\u0600-\u06ff]")


class UserCreate(BaseModel):
    full_name_ar: str = Field(min_length=1, max_length=150)
    full_name_en: str | None = Field(default=None, max_length=150)
    identity_number: str = Field(min_length=9, max_length=9)
    id_image_base64: str = Field(min_length=1, max_length=7_000_000)
    phone: MobilePhone
    address: str = Field(min_length=1, max_length=1000)
    branch_id: int = Field(gt=0)
    role: Literal["manager", "employee"] = "employee"
    is_active: bool = True
    can_manage_exchange_rates: bool = False
    can_manage_branches: bool = False
    can_manage_users: bool = False
    can_manage_system_settings: bool = False
    can_trade_currency: bool = False
    can_issue_transfers: bool = True
    can_payout_transfers: bool = True
    can_view_financial_reports: bool = False
    can_manage_cashboxes: bool = False
    can_view_customer_documents: bool = False
    can_view_customers: bool = False
    can_manage_customers: bool = False
    username: str = Field(min_length=3, max_length=100)
    initial_password: str = Field(min_length=12, max_length=128)
    hourly_wage_ils: Decimal = Field(ge=0, max_digits=12, decimal_places=2)

    model_config = ConfigDict(extra="forbid")

    @field_validator("full_name_ar")
    @classmethod
    def normalize_arabic_name(cls, value: str) -> str:
        value = value.strip()
        if not value or not _ARABIC_PATTERN.search(value):
            raise ValueError("Arabic full name must contain Arabic characters")
        return value

    @field_validator("address", "username")
    @classmethod
    def trim_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("This field cannot be empty")
        return value

    @field_validator("full_name_en")
    @classmethod
    def normalize_optional_english_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip() or None

    @field_validator("identity_number")
    @classmethod
    def validate_identity_number(cls, value: str) -> str:
        if not _IDENTITY_PATTERN.fullmatch(value):
            raise ValueError("Identity number must be exactly 9 English digits")
        return value

    @field_validator("username")
    @classmethod
    def validate_username(cls, value: str) -> str:
        if not _USERNAME_PATTERN.fullmatch(value):
            raise ValueError(
                "Username must contain 3-100 English letters, digits, dots, "
                "underscores or hyphens"
            )
        return value


class EmployeeDocumentExtractionRequest(CustomerDocumentExtractionRequest):
    # Employees are identified by the 9-digit Palestinian ID only.
    document_type: Literal["palestinian_id"] = "palestinian_id"


class UserUpdate(BaseModel):
    full_name_ar: str | None = Field(default=None, min_length=1, max_length=150)
    full_name_en: str | None = Field(default=None, max_length=150)
    identity_number: str | None = Field(default=None, min_length=9, max_length=9)
    id_image_base64: str | None = Field(default=None, max_length=7_000_000)
    phone: MobilePhone | None = None
    address: str | None = Field(default=None, min_length=1, max_length=1000)
    branch_id: int | None = Field(default=None, gt=0)
    role: Literal["manager", "employee"] | None = None
    username: str | None = Field(default=None, min_length=3, max_length=100)

    model_config = ConfigDict(extra="forbid")

    @field_validator("full_name_ar")
    @classmethod
    def validate_arabic_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value or not _ARABIC_PATTERN.search(value):
            raise ValueError("Arabic full name must contain Arabic characters")
        return value

    @field_validator(
        "identity_number",
        "address",
        "username",
    )
    @classmethod
    def trim_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("This field cannot be empty")
        return value

    @field_validator("full_name_en")
    @classmethod
    def normalize_optional_english_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip() or None

    @field_validator("identity_number")
    @classmethod
    def validate_optional_identity_number(cls, value: str | None) -> str | None:
        if value is not None and not _IDENTITY_PATTERN.fullmatch(value):
            raise ValueError("Identity number must be exactly 9 English digits")
        return value

    @field_validator("username")
    @classmethod
    def validate_optional_username(cls, value: str | None) -> str | None:
        if value is not None and not _USERNAME_PATTERN.fullmatch(value):
            raise ValueError(
                "Username must contain 3-100 English letters, digits, dots, "
                "underscores or hyphens"
            )
        return value

    @model_validator(mode="after")
    def validate_changes(self):
        if not self.model_fields_set:
            raise ValueError("At least one user field must be provided")
        for field in (
            "full_name_ar",
            "identity_number",
            "phone",
            "address",
            "branch_id",
            "role",
            "username",
        ):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class UserStatusUpdate(BaseModel):
    is_active: bool


class UserPermissionsUpdate(BaseModel):
    can_manage_exchange_rates: bool | None = None
    can_manage_branches: bool | None = None
    can_manage_users: bool | None = None
    can_manage_system_settings: bool | None = None
    can_trade_currency: bool | None = None
    can_issue_transfers: bool | None = None
    can_payout_transfers: bool | None = None
    can_view_financial_reports: bool | None = None
    can_manage_cashboxes: bool | None = None
    can_view_customer_documents: bool | None = None
    can_view_customers: bool | None = None
    can_manage_customers: bool | None = None

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def validate_changes(self):
        if not self.model_fields_set:
            raise ValueError("At least one permission must be provided")
        if any(getattr(self, field) is None for field in self.model_fields_set):
            raise ValueError("Permission values cannot be null")
        return self


class HourlyWageUpdate(BaseModel):
    hourly_wage_ils: Decimal = Field(ge=0, max_digits=12, decimal_places=2)


class UserResponse(BaseModel):
    user_id: int
    employee_number: int
    branch_id: int
    full_name_ar: str
    full_name_en: str | None
    identity_number: str | None
    has_id_image: bool
    phone: str | None
    address: str | None
    username: str
    role: str
    is_active: bool
    must_change_password: bool
    hourly_wage_ils: Decimal | None
    created_at: datetime
    created_by_user_id: int | None
    can_manage_exchange_rates: bool
    can_manage_branches: bool
    can_manage_users: bool
    can_manage_system_settings: bool
    can_trade_currency: bool
    can_issue_transfers: bool
    can_payout_transfers: bool
    can_view_financial_reports: bool
    can_manage_cashboxes: bool
    can_view_customer_documents: bool
    can_view_customers: bool
    can_manage_customers: bool


class UserBranchHistoryResponse(BaseModel):
    history_id: int
    old_branch_id: int | None
    new_branch_id: int
    effective_at: datetime
    changed_by_user_id: int | None


class UserWageHistoryResponse(BaseModel):
    history_id: int
    old_wage_ils: Decimal | None
    new_wage_ils: Decimal
    effective_at: datetime
    changed_by_user_id: int | None


class UserAuditEventResponse(BaseModel):
    event_id: int
    event_type: str
    actor_user_id: int | None
    target_user_id: int | None
    branch_id: int | None
    changes: dict
    created_at: datetime
