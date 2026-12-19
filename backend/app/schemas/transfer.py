
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class TransferCreate(BaseModel):
    customer_id: int = Field(gt=0)
    beneficiary_id: int = Field(gt=0)
    currency_id: int = Field(gt=0)
    receiving_branch_id: int = Field(gt=0)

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
