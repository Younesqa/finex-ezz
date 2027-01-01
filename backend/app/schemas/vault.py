from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.cashbox import CashboxMovement, CurrencyBalance, CurrencyStatement
from app.schemas.exchange import CurrencyId, Money

VaultRequestStatus = Literal["pending", "approved", "rejected", "cancelled"]
VaultDirection = Literal["from_vault", "to_vault"]


class VaultView(BaseModel):
    """The cash of the branch that is in no employee's cashbox."""

    branch_id: int
    branch_name: str
    balances: list[CurrencyBalance]


class VaultStatement(BaseModel):
    currencies: list[CurrencyStatement]
    movements: list[CashboxMovement]
    movement_count: int


class VaultRequestCreate(BaseModel):
    """from_vault: into the own cashbox; to_vault: back from it."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    direction: VaultDirection
    currency_id: CurrencyId
    amount: Money
    notes: str | None = Field(default=None, max_length=500)


class VaultRequestDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    decision: Literal["approve", "reject"]
    reason: str | None = Field(default=None, max_length=500)


class VaultRequestView(BaseModel):
    request_id: int
    direction: VaultDirection
    currency_code: str
    amount: Decimal
    notes: str | None
    status: VaultRequestStatus
    requested_by: int
    requested_by_name: str
    created_at: datetime
    decided_by_name: str | None
    decided_at: datetime | None
    decision_reason: str | None
    # The voucher of the movement, once it is posted.
    journal_entry_id: int | None
