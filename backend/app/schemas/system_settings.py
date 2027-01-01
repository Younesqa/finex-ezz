import base64
import binascii
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.phone import MobileOrLandlinePhone

Limit = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=2)]
Paper = Literal["A4", "80mm"]

MAX_LOGO_BYTES = 300 * 1024
_REQUIRED = (
    "company_name_ar", "receipt_show_logo", "receipt_show_address", "receipt_paper",
    "transfer_approval_threshold_usd", "exchange_approval_threshold_usd",
    "customer_identification_threshold_usd",
)


class ReceiptSettingsView(BaseModel):
    """What the printed receipts show; every employee prints them."""

    # Null until a manager has entered it.
    company_name_ar: str | None = None
    company_name_en: str | None = None
    company_phone: str | None = None
    company_address: str | None = None
    company_email: str | None = None
    # PNG or JPEG, base64.
    company_logo: str | None = None
    receipt_show_logo: bool = True
    receipt_show_address: bool = True
    receipt_footer: str | None = None
    receipt_paper: Paper = "A4"


class SystemSettingsView(ReceiptSettingsView):
    # Null: no limit.
    transfer_max_usd: Decimal | None = None
    transfer_approval_threshold_usd: Decimal | None = None
    exchange_approval_threshold_usd: Decimal | None = None
    customer_identification_threshold_usd: Decimal | None = None
    # Fixed by the server, for information.
    password_min_length: int
    access_token_minutes: int
    updated_at: datetime | None
    updated_by_name: str | None


class SystemSettingsUpdate(BaseModel):
    """Only what is sent is changed; null clears an optional setting."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    company_name_ar: str | None = Field(default=None, min_length=1, max_length=150)
    company_name_en: str | None = Field(default=None, max_length=150)
    company_phone: MobileOrLandlinePhone | None = None
    company_address: str | None = Field(default=None, max_length=300)
    company_email: str | None = Field(
        default=None, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    company_logo: str | None = Field(default=None, max_length=410_000)
    receipt_show_logo: bool | None = None
    receipt_show_address: bool | None = None
    receipt_footer: str | None = Field(default=None, max_length=300)
    receipt_paper: Paper | None = None
    transfer_max_usd: Limit | None = None
    transfer_approval_threshold_usd: Limit | None = None
    exchange_approval_threshold_usd: Limit | None = None
    customer_identification_threshold_usd: Limit | None = None

    @field_validator("company_logo")
    @classmethod
    def _check_logo(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            image = base64.b64decode(value, validate=True)
        except (binascii.Error, ValueError) as error:
            raise ValueError("الشعار ليس بترميز صالح.") from error
        if len(image) > MAX_LOGO_BYTES:
            raise ValueError("حجم الشعار يجب ألا يتجاوز 300 كيلوبايت.")
        if not image.startswith((b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n")):
            raise ValueError("يجب أن يكون الشعار بصيغة JPEG أو PNG.")
        return value

    @model_validator(mode="after")
    def _check_required(self):
        for name in _REQUIRED:
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f"{name}: لا يمكن ترك هذا الإعداد فارغاً.")
        return self
