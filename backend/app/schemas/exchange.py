from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.exchange_rate import ExchangeRateResponse

Money = Annotated[Decimal, Field(gt=0, max_digits=17, decimal_places=2)]
CurrencyId = Annotated[int, Field(gt=0, le=2**31 - 1)]
ExchangeStatus = Literal["pending", "completed", "rejected", "cancelled"]


class ExchangeCreate(BaseModel):
    """buy: the company receives the base currency and pays the quote currency."""

    model_config = ConfigDict(extra="forbid")

    operation: Literal["buy", "sell"]
    category: Literal["quick", "cash"] = "quick"
    base_currency_id: CurrencyId
    quote_currency_id: CurrencyId
    base_amount: Money
    quote_amount: Money
    rate: Decimal = Field(gt=0, max_digits=17, decimal_places=8)
    customer_id: CurrencyId | None = None
    notes: str | None = Field(default=None, max_length=500)


class ExchangeDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approve", "reject", "cancel"]
    notes: str | None = Field(default=None, max_length=500)


class ExchangeResponse(BaseModel):
    transaction_id: int
    operation: Literal["buy", "sell"]
    category: str
    status: str
    base_currency_code: str
    quote_currency_code: str
    base_amount: Decimal
    quote_amount: Decimal
    rate: Decimal
    current_rate: Decimal | None    # of the managers, for whoever decides
    customer_id: int | None
    customer_name: str | None
    employee_id: int
    employee_name: str
    branch_name: str
    notes: str | None
    review_notes: str | None
    reviewed_by_name: str | None
    created_at: datetime
    cancel_reason: str | None = None    # of one that was completed before
    # Whether the caller may take it back now; see finex_api_cancel_exchange().
    can_cancel: bool = False


class ExchangeCurrency(BaseModel):
    currency_id: int
    currency_code: str
    available: bool    # it has an accounting valuation in the branch


class ExchangeOptions(BaseModel):
    currencies: list[ExchangeCurrency]
    rates: list[ExchangeRateResponse]
    approval_threshold_usd: Decimal | None
