import re
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic_core import PydanticCustomError

from app.schemas.phone import MobilePhone


DocumentType = Literal["palestinian_id", "passport", "other"]
CustomerStatus = Literal["regular", "occasional", "walk_in", "former"]


def normalize_document_number(document_number: str) -> str:
    """The form that is stored and compared, so that one identity has one spelling."""
    return document_number.strip().upper()


def validate_document(document_type: str, document_number: str) -> None:
    if document_type == "palestinian_id":
        if not re.fullmatch(r"[0-9]{9}", document_number):
            raise ValueError("Palestinian ID must contain exactly 9 digits")

    elif document_type == "passport":
        if not re.fullmatch(r"[A-Za-z0-9]+", document_number):
            raise ValueError("Passport number must contain English letters and digits")

    elif document_type == "other":
        if not document_number.strip():
            raise ValueError("Document number cannot be empty")


# =========================
# Customer Schemas
# =========================

class CustomerCreate(BaseModel):
    full_name_ar: str = Field(min_length=1, max_length=200)
    full_name_en: str | None = Field(default=None, max_length=200)
    street: str | None = Field(default=None, max_length=200)
    city: str | None = Field(default=None, max_length=100)
    phone: MobilePhone
    country: str = Field(default="Palestine", max_length=100)
    work_sector: str | None = Field(default=None, max_length=150)
    profession: str | None = Field(default=None, max_length=150)
    notes: str | None = Field(default=None, max_length=4000)
    customer_status: CustomerStatus | None = "regular"
    document_type: DocumentType
    document_number: str = Field(min_length=1, max_length=50)
    document_image_base64: str = Field(min_length=1, max_length=7_000_000)

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def validate_customer(self):
        if not self.full_name_ar.strip():
            raise ValueError("Arabic customer name cannot be empty")
        if not re.search(r"[\u0600-\u06ff]", self.full_name_ar):
            raise ValueError("Customer name must contain Arabic characters")
        validate_document(self.document_type, self.document_number)
        return self


class CustomerUpdate(BaseModel):
    full_name_ar: str | None = Field(default=None, min_length=1, max_length=200)
    full_name_en: str | None = Field(default=None, max_length=200)
    street: str | None = Field(default=None, max_length=200)
    city: str | None = Field(default=None, max_length=100)
    phone: MobilePhone | None = None
    country: str | None = Field(default=None, max_length=100)
    work_sector: str | None = Field(default=None, max_length=150)
    profession: str | None = Field(default=None, max_length=150)
    notes: str | None = Field(default=None, max_length=4000)
    customer_status: CustomerStatus | None = None
    document_type: DocumentType | None = None
    document_number: str | None = Field(default=None, min_length=1, max_length=50)
    document_image_base64: str | None = Field(
        default=None,
        min_length=1,
        max_length=7_000_000,
    )

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def validate_customer(self):
        if self.full_name_ar is not None and not self.full_name_ar.strip():
            raise ValueError("Arabic customer name cannot be empty")
        if self.full_name_ar is not None and not re.search(
            r"[\u0600-\u06ff]",
            self.full_name_ar,
        ):
            raise ValueError("Customer name must contain Arabic characters")
        # Omitting the phone keeps the stored number; null would erase it.
        if "phone" in self.model_fields_set and self.phone is None:
            raise PydanticCustomError(
                "phone_number_required", "رقم هاتف الزبون إلزامي ولا يمكن حذفه"
            )

        if self.document_type is not None and self.document_number is not None:
            validate_document(self.document_type, self.document_number)

        return self


class CustomerResponse(BaseModel):
    customer_id: int
    full_name_ar: str | None
    full_name_en: str | None
    street: str | None
    city: str | None
    phone: str | None
    country: str | None
    work_sector: str | None
    customer_status: str | None
    document_type: str | None
    document_number: str | None
    has_document_image: bool
    profession: str | None
    notes: str | None
    branch_id: int | None
    created_by_user_id: int | None
    is_active: bool
    created_at: datetime | None

    model_config = ConfigDict(from_attributes=True)


class CustomerStatusUpdate(BaseModel):
    is_active: bool


class CustomerDocumentCheck(BaseModel):
    document_type: DocumentType
    document_number: str = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def validate_customer_document(self):
        validate_document(self.document_type, self.document_number)
        return self


class CustomerDocumentCheckResponse(BaseModel):
    exists: bool


class CustomerDocumentExtractionRequest(BaseModel):
    document_type: Literal["palestinian_id", "passport"]
    document_image_base64: str = Field(min_length=1, max_length=7_000_000)

    model_config = ConfigDict(extra="forbid")


class CustomerDocumentExtractionResponse(BaseModel):
    full_name_ar: str | None = None
    full_name_en: str | None = None
    document_number: str | None = None
    country: str | None = None
    city: str | None = None
    confidence: dict[str, float]
    needs_review: bool = True


class CustomerStatementItem(BaseModel):
    transaction_id: int
    transaction_type: str
    transaction_status: str
    created_at: datetime
    amount: Decimal
    from_currency: str
    converted_amount: Decimal | None
    to_currency: str
    exchange_rate: Decimal | None
    transfer_reference: str | None
    payout_status: str | None
    branch_name: str | None
    employee_name: str | None


class CustomerStatementResponse(BaseModel):
    customer_id: int
    customer_name: str
    items: list[CustomerStatementItem]
    skip: int
    limit: int
    has_more: bool
    currencies: list[str]


# =========================
# Beneficiary Schemas
# =========================

class BeneficiaryCreate(BaseModel):
    customer_id: int = Field(gt=0)
    full_name_ar: str = Field(min_length=1, max_length=200)
    full_name_en: str | None = Field(default=None, max_length=200)
    phone: MobilePhone | None = None
    country: str = Field(default="Palestine", max_length=100)
    city: str | None = Field(default=None, max_length=100)
    address: str | None = Field(default=None, max_length=255)
    document_type: DocumentType | None = None
    document_number: str | None = Field(default=None, max_length=50)

    @model_validator(mode="after")
    def validate_beneficiary(self):
        if not self.full_name_ar.strip():
            raise ValueError("Arabic beneficiary name cannot be empty")

        if self.document_type is not None and self.document_number is not None:
            validate_document(self.document_type, self.document_number)

        return self


class BeneficiaryUpdate(BaseModel):
    full_name_ar: str | None = Field(default=None, min_length=1, max_length=200)
    full_name_en: str | None = Field(default=None, max_length=200)
    phone: MobilePhone | None = None
    country: str | None = Field(default=None, max_length=100)
    city: str | None = Field(default=None, max_length=100)
    address: str | None = Field(default=None, max_length=255)
    document_type: DocumentType | None = None
    document_number: str | None = Field(default=None, max_length=50)

    @model_validator(mode="after")
    def validate_beneficiary(self):
        if self.full_name_ar is not None and not self.full_name_ar.strip():
            raise ValueError("Arabic beneficiary name cannot be empty")

        if self.document_type is not None and self.document_number is not None:
            validate_document(self.document_type, self.document_number)

        return self


class BeneficiaryResponse(BaseModel):
    beneficiary_id: int
    customer_id: int
    full_name_ar: str
    full_name_en: str | None
    phone: str | None
    country: str
    city: str | None
    address: str | None
    document_type: str | None
    document_number: str | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
