from datetime import datetime
from decimal import Decimal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class ValuationRateCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    currency_id: int = Field(gt=0)
    usd_per_unit: Decimal = Field(gt=0, max_digits=18, decimal_places=8)
    # Without a date the rate applies from the moment it is registered.
    effective_at: AwareDatetime | None = None
    approval_source: str = Field(min_length=3, max_length=300)
    notes: str | None = Field(default=None, max_length=500)


class ValuationRate(BaseModel):
    valuation_id: int
    currency_id: int
    currency_code: str
    base_currency_code: str
    branch_id: int
    usd_per_unit: Decimal
    effective_at: datetime
    approval_source: str
    notes: str | None
    created_at: datetime
    created_by_name: str | None
    cancelled_at: datetime | None
    cancelled_by_name: str | None
    # current, scheduled, superseded or cancelled
    status: str


class ValuationCurrency(BaseModel):
    currency_id: int
    currency_code: str
    is_active: bool
    # True when the user's branch has a rate in force, or for USD.
    enabled: bool


class ValuationRates(BaseModel):
    currencies: list[ValuationCurrency]
    rates: list[ValuationRate]
