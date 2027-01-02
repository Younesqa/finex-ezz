from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

VoucherKind = Literal[
    "expense", "tax", "capital", "exchange", "transfer_collect", "transfer_payout",
    "customer_voucher", "expense_void", "opening_balance", "opening_void", "vault",
    "closing_difference", "customer_transfer", "customer_transfer_void",
    "capital_void", "transfer_cancel", "exchange_cancel",
]

CustomerVoucherPurpose = Literal[
    "customer_deposit", "customer_withdrawal", "receivable_settlement", "credit_advance",
]


class ExpenseCategory(BaseModel):
    category_code: str
    category_name: str
    is_tax: bool


class ExpenseBalance(BaseModel):
    currency_id: int
    currency_code: str
    balance: Decimal
    # False: nothing can be paid in this currency, because it has no official rate.
    accounting_enabled: bool


class ExpenseOptions(BaseModel):
    """What the signed-in employee may choose, and what the own cashbox holds."""

    categories: list[ExpenseCategory]
    balances: list[ExpenseBalance]


class ExpenseCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category_code: str = Field(min_length=1, max_length=30)
    currency_id: int = Field(gt=0, le=2**31 - 1)
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=2)
    description: str | None = Field(default=None, max_length=500)

    @field_validator("description")
    @classmethod
    def _no_empty_text(cls, value: str | None) -> str | None:
        return (value or "").strip() or None


class CustomerVoucherCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    customer_id: int = Field(gt=0, le=2**31 - 1)
    purpose: CustomerVoucherPurpose
    currency_id: int = Field(gt=0, le=2**31 - 1)
    amount: Decimal = Field(gt=0, max_digits=16, decimal_places=2)
    description: str | None = Field(default=None, max_length=500)

    @field_validator("description")
    @classmethod
    def _no_empty_text(cls, value: str | None) -> str | None:
        return (value or "").strip() or None


class CustomerTransferCreate(BaseModel):
    """Moves an amount between the accounts of two customers. No cash moves."""

    model_config = ConfigDict(extra="forbid")

    from_customer_id: int = Field(gt=0, le=2**31 - 1)
    to_customer_id: int = Field(gt=0, le=2**31 - 1)
    currency_id: int = Field(gt=0, le=2**31 - 1)
    amount: Decimal = Field(gt=0, max_digits=16, decimal_places=2)
    description: str | None = Field(default=None, max_length=500)

    @field_validator("description")
    @classmethod
    def _no_empty_text(cls, value: str | None) -> str | None:
        return (value or "").strip() or None


class CustomerBalance(BaseModel):
    currency_id: int
    currency_code: str
    # Above zero the company owes the customer, below zero the customer owes it.
    balance: Decimal


class CustomerAccountEntry(BaseModel):
    entry_id: int
    purpose: CustomerVoucherPurpose | Literal[
        "opening_balance", "opening_void", "transfer_out", "transfer_in", "transfer_void"]
    currency_code: str
    is_deposit: bool
    amount: Decimal
    balance_after: Decimal
    description: str | None
    created_at: datetime
    performed_by: str


class CustomerAccount(BaseModel):
    """The balances now, and one page of the vouchers, newest first."""

    customer_id: int
    customer_name: str
    balances: list[CustomerBalance]
    entries: list[CustomerAccountEntry]


class OpeningBalanceCreate(BaseModel):
    """The cash of a cashbox, or what a customer had (above zero) or owed (below zero)."""

    model_config = ConfigDict(extra="forbid")

    cashbox_id: int | None = Field(default=None, gt=0, le=2**31 - 1)
    customer_id: int | None = Field(default=None, gt=0, le=2**31 - 1)
    currency_id: int | None = Field(default=None, gt=0, le=2**31 - 1)
    amount: Decimal = Field(max_digits=16, decimal_places=2)
    description: str | None = Field(default=None, max_length=500)

    @field_validator("description")
    @classmethod
    def _no_empty_text(cls, value: str | None) -> str | None:
        return (value or "").strip() or None

    @model_validator(mode="after")
    def _one_target(self):
        if (self.cashbox_id is None) == (self.customer_id is None):
            raise ValueError("Either cashbox_id or customer_id is required")
        if (self.customer_id is None) != (self.currency_id is None):
            raise ValueError("currency_id belongs to customer_id; a cashbox has its own")
        if self.amount == 0 or (self.amount < 0 and self.customer_id is None):
            raise ValueError("Invalid amount")
        return self


class OpeningBalance(BaseModel):
    entry_id: int
    is_cashbox: bool
    # Of the employee who has the cashbox, or of the customer.
    name: str
    currency_code: str
    amount: Decimal
    description: str | None
    created_at: datetime
    performed_by: str
    void_reason: str | None


class CashArchiveOwner(BaseModel):
    user_id: int
    full_name: str


class CashArchiveTotal(BaseModel):
    currency_code: str
    total_in: Decimal
    total_out: Decimal


class CashArchiveMovement(BaseModel):
    movement_id: int
    is_deposit: bool
    amount: Decimal
    currency_code: str
    balance_after: Decimal
    # None: the vault of the branch.
    cashbox_owner: str | None
    performed_by: str
    created_at: datetime
    # The voucher of the movement, as Voucher shows it.
    entry_id: int | None
    kind: VoucherKind | None
    category_name: str | None
    description: str | None
    transfer_reference: str | None
    void_reason: str | None
    voids_entry_id: int | None


class CashArchive(BaseModel):
    """[totals] and [movement_count] are of the whole filter, [movements] is one page,
    newest first. [owners]: whoever has or had a cashbox in the branch."""

    owners: list[CashArchiveOwner]
    totals: list[CashArchiveTotal]
    movement_count: int
    movements: list[CashArchiveMovement]


class CapitalTotal(BaseModel):
    currency_code: str
    amount: Decimal


class CapitalDeposit(BaseModel):
    entry_id: int
    # None: the vault of the branch.
    cashbox_owner: str | None
    currency_code: str
    amount: Decimal
    notes: str | None
    created_at: datetime
    performed_by: str
    void_reason: str | None


class Capital(BaseModel):
    """What the owner put into the branch, without the voided deposits, and one page of the
    deposits, newest first, also the voided ones."""

    totals: list[CapitalTotal]
    deposits: list[CapitalDeposit]


class ExpenseVoid(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    reason: str = Field(min_length=5, max_length=500)


class VoucherMovement(BaseModel):
    is_deposit: bool
    amount: Decimal
    currency_code: str


class Voucher(BaseModel):
    """A posted entry. [entry_id] is its number. Without [movements] it moved no cash."""

    entry_id: int
    kind: VoucherKind
    created_at: datetime
    movements: list[VoucherMovement]
    category_name: str | None
    description: str | None
    transfer_reference: str | None
    performed_by: str
    # Why this expense was voided, and which expense this entry voids. Without defaults a
    # database before c7a5d2e8f413 could not be read.
    void_reason: str | None = None
    voids_entry_id: int | None = None
