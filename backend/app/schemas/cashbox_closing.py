from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.exchange import CurrencyId

ClosingStatus = Literal["pending", "closed", "rejected", "cancelled"]
Counted = Annotated[Decimal, Field(ge=0, max_digits=17, decimal_places=2)]


class CurrencyCount(BaseModel):
    model_config = ConfigDict(extra="forbid")

    currency_id: CurrencyId
    # The balance that was shown while counting; refused if it is another one by now.
    expected: Counted
    counted: Counted


class CashboxClose(BaseModel):
    """Every currency of the own cashbox."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    counts: list[CurrencyCount] = Field(min_length=1, max_length=20)
    # Required when something is missing or too much.
    notes: str | None = Field(default=None, max_length=500)


class ClosingDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    decision: Literal["approve", "reject"]
    reason: str | None = Field(default=None, max_length=500)


class ShiftCurrency(BaseModel):
    currency_id: int
    currency_code: str
    opening_balance: Decimal
    total_in: Decimal
    total_out: Decimal
    expected: Decimal


class ClosedCurrency(ShiftCurrency):
    counted: Decimal
    # Negative: cash was missing.
    difference: Decimal


class ClosingView(BaseModel):
    closing_id: int
    status: ClosingStatus
    employee_id: int
    employee_name: str
    # Null: the first shift that was ever closed.
    opened_at: datetime | None
    created_at: datetime
    notes: str | None
    decided_by_name: str | None
    decided_at: datetime | None
    decision_reason: str | None
    # The voucher of the differences.
    journal_entry_id: int | None
    # When the employee opened the next shift.
    reopened_at: datetime | None
    currencies: list[ClosedCurrency]


class ShiftView(BaseModel):
    """The own cashbox now."""

    # open; or pending or closed: no movement is possible.
    status: Literal["open", "pending", "closed"]
    opened_at: datetime | None
    currencies: list[ShiftCurrency]
    # The one that keeps it from being open.
    closing: ClosingView | None
