
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field, ConfigDict


class OwnerCapitalDepositRequest(BaseModel):
    cashbox_id: int = Field(gt=0)
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=2)
    idempotency_key: UUID
    notes: str | None = Field(default=None, max_length=500)


class CashboxMovementResponse(BaseModel):
    cashbox_transaction_id: int
    journal_entry_id: int
    amount: str
    currency_id: int
    status: str

    model_config = ConfigDict(from_attributes=True)
