from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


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


class TransferCurrency(BaseModel):
    currency_id: int
    currency_code: str
    # False when no accounting valuation rate exists, so a transfer would be refused.
    available: bool


class TransferCreateResponse(BaseModel):
    transaction_id: int
    transfer: TransferView
    qr_token: str | None = None
    qr_expires_at: str | None = None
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
