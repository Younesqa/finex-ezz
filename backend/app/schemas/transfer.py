from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class TransferCreate(BaseModel):
    customer_id: int = Field(gt=0)
    beneficiary_id: int = Field(gt=0)
    currency_id: int = Field(gt=0)
    receiving_branch_id: int = Field(gt=0)
    idempotency_key: UUID | None = None

    amount: Decimal = Field(
        gt=Decimal("0"),
        max_digits=18,
        decimal_places=2,
    )

    fee_amount: Decimal = Field(
        default=Decimal("0"),
        ge=Decimal("0"),
        max_digits=18,
        decimal_places=2,
    )


class TransferCollectCreate(BaseModel):
    cashbox_id: int = Field(gt=0)
    idempotency_key: UUID | None = None


class TransferPayoutCreate(BaseModel):
    cashbox_id: int = Field(gt=0)
    idempotency_key: UUID | None = None


class TransferView(BaseModel):
    """What the app shows for a transfer. Amounts are serialized as strings."""

    transaction_id: int
    transfer_reference: str
    transaction_type: str
    transaction_status: str
    payout_status: str
    amount: Decimal
    fee_amount: Decimal
    currency_id: int
    currency_code: str
    # Where the names come from: 'snapshot' kept at the collection, 'live' before it, or
    # 'not_recorded' (current records) for transfers paid before snapshots existed.
    # Null, like the names, for a branch that may not see them.
    beneficiary_data: str | None
    sender_name: str | None
    beneficiary_name: str | None
    beneficiary_phone: str | None
    beneficiary_city: str | None
    beneficiary_document_type: str | None
    beneficiary_document_last4: str | None
    sending_branch_id: int
    sending_branch_name: str
    receiving_branch_id: int | None
    receiving_branch_name: str | None
    created_at: datetime
    paid_at: datetime | None
    # Active cashboxes of the caller's branch in this currency, without balances.
    cashbox_ids: list[int]
    # Null when the transfer needed no approval. It is collected only once 'approved'.
    approval_status: str | None
    # What the QR code holds. Null when it was encrypted with a key that was replaced.
    qr_token: str | None = None
    # Why it was cancelled, for the sending branch only.
    cancel_reason: str | None = None
    # Whether the caller may cancel it now; see finex_api_cancel_transfer().
    can_cancel: bool = False


class CancelRequest(BaseModel):
    """Of a transfer or an exchange."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    reason: str = Field(min_length=5, max_length=500)


TransferApprovalStatus = Literal["pending", "approved", "rejected"]


class TransferApprovalView(TransferView):
    """A large transfer of an employee, for the managers of the branch and the employee."""

    approval_status: TransferApprovalStatus
    amount_usd: Decimal
    requested_by_name: str
    requested_at: datetime
    reviewed_by_name: str | None
    reviewed_at: datetime | None
    review_notes: str | None


class TransferDecision(BaseModel):
    decision: Literal["approve", "reject"]
    reason: str | None = Field(default=None, max_length=500)

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def _check_reason(self):
        self.reason = (self.reason or "").strip() or None
        if self.reason is None and self.decision == "approve":
            return self
        if len(self.reason or "") < 5:
            raise ValueError("السبب مطلوب (من 5 إلى 500 حرف).")
        return self


class TransfersToday(BaseModel):
    issued: int


class TransferCurrency(BaseModel):
    currency_id: int
    currency_code: str
    # False when no accounting valuation rate exists, so a transfer would be refused.
    available: bool
    # The fee that the manager of the branch set: an amount in this currency, or percent
    # of the amount of the transfer. Null: the employee enters it.
    fee_type: Literal["fixed", "percent"] | None
    fee_value: Decimal | None


class TransferFeeRule(BaseModel):
    currency_id: int = Field(gt=0, le=2**31 - 1)
    fee_type: Literal["fixed", "percent", "manual"]
    fee_value: Decimal | None = Field(default=None, ge=0, max_digits=17, decimal_places=2)

    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def _check_value(self):
        if (self.fee_value is None) != (self.fee_type == "manual"):
            raise ValueError("أدخل قيمة العمولة.")
        if self.fee_type == "percent" and self.fee_value > 100:
            raise ValueError("النسبة لا تزيد على 100%.")
        return self


class TransferCreateResponse(BaseModel):
    transaction_id: int
    transfer: TransferView
    qr_token: str | None = None
    already_processed: bool = False


class TransferOperationResponse(BaseModel):
    transaction_id: int
    journal_entry_id: int
    message: str
    transfer: TransferView


class TransferResponse(BaseModel):
    transaction_id: int
    transaction_type: str
    transaction_status: str
    customer_id: int | None
    beneficiary_id: int | None
    from_currency_id: int
    to_currency_id: int
    amount: Decimal
    exchange_rate: Decimal | None
    converted_amount: Decimal | None
    notes: str | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class TransferDetailResponse(BaseModel):
    transfer_id: int
    transaction_id: int
    fee_amount: Decimal
    fee_currency_id: int | None
    sending_branch_id: int
    receiving_branch_id: int | None
    payout_branch_id: int | None
    payout_cashbox_id: int | None
    payout_user_id: int | None
    payout_status: str
    paid_at: datetime | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
