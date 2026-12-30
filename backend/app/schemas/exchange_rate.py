from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ExchangeRateValue = Field(
    gt=Decimal("0"),
    max_digits=18,
    decimal_places=8,
)


class ExchangeRateCreate(BaseModel):
    base_currency_id: int = Field(gt=0)
    quote_currency_id: int = Field(gt=0)
    buy_rate: Decimal = ExchangeRateValue
    sell_rate: Decimal = ExchangeRateValue
    margin_percent: Decimal = Field(default=Decimal(0), ge=0, le=5, decimal_places=2)

    @model_validator(mode="after")
    def validate_currency_pair(self):
        if self.base_currency_id == self.quote_currency_id:
            raise ValueError("Base and quote currencies must be different")
        return self


class ExchangeRateUpdate(BaseModel):
    buy_rate: Decimal | None = Field(
        default=None,
        gt=Decimal("0"),
        max_digits=18,
        decimal_places=8,
    )
    sell_rate: Decimal | None = Field(
        default=None,
        gt=Decimal("0"),
        max_digits=18,
        decimal_places=8,
    )
    margin_percent: Decimal | None = Field(default=None, ge=0, le=5, decimal_places=2)

    @model_validator(mode="after")
    def validate_at_least_one_rate(self):
        if self.buy_rate is None and self.sell_rate is None and self.margin_percent is None:
            raise ValueError("At least one rate value must be provided")
        return self


class ExchangeRateResponse(BaseModel):
    rate_id: int
    base_currency_id: int
    quote_currency_id: int
    buy_rate: Decimal
    sell_rate: Decimal
    margin_percent: Decimal
    updated_by: int
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ExchangeRateHistoryResponse(BaseModel):
    history_id: int
    rate_id: int
    base_currency_id: int
    quote_currency_id: int
    old_buy_rate: Decimal | None
    old_sell_rate: Decimal | None
    new_buy_rate: Decimal
    new_sell_rate: Decimal
    old_margin_percent: Decimal | None
    new_margin_percent: Decimal | None
    changed_by: int
    changed_at: datetime
    change_type: str

    model_config = ConfigDict(from_attributes=True)
