
from datetime import datetime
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


class CurrencyBalance(BaseModel):
    cashbox_id: int
    currency_id: int
    currency_code: str
    currency_name: str
    currency_symbol: str | None
    balance: Decimal
    # False: the balance is shown, but no operation can be posted in this currency.
    accounting_enabled: bool


class EmployeeCashbox(BaseModel):
    """One employee's cashbox: a separate balance for each currency."""

    user_id: int
    full_name: str
    is_active: bool
    branch_id: int
    branch_name: str
    balances: list[CurrencyBalance]


class CurrencyStatement(BaseModel):
    currency_code: str
    opening_balance: Decimal
    total_in: Decimal
    total_out: Decimal
    closing_balance: Decimal
    movement_count: int


class CashboxMovement(BaseModel):
    cashbox_transaction_id: int
    currency_code: str
    branch_name: str
    transaction_type: str
    amount: Decimal
    balance_before: Decimal
    balance_after: Decimal
    notes: str | None
    created_at: datetime
    performed_by: str
    transfer_reference: str | None
    journal_entry_number: str | None


class CashboxStatement(BaseModel):
    user_id: int
    full_name: str
    currencies: list[CurrencyStatement]
    movements: list[CashboxMovement]
    movement_count: int
