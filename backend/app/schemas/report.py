from datetime import datetime, time
from decimal import Decimal

from pydantic import BaseModel


class AccountAmount(BaseModel):
    account_code: str
    account_name: str
    amount_usd: Decimal


class BalanceSheet(BaseModel):
    """Everything posted in the branch before [as_of]."""

    branch_name: str
    as_of: datetime
    assets: list[AccountAmount]
    liabilities: list[AccountAmount]
    equity: list[AccountAmount]
    # Revenue less expenses since the first entry: the books are never closed.
    accumulated_result: Decimal
    total_assets: Decimal
    total_liabilities: Decimal
    total_equity: Decimal
    # Zero, unless the books are wrong.
    difference: Decimal


class EmployeeCurrencyActivity(BaseModel):
    """[bought] and [sold] are in the base currency of the pairs."""

    currency_code: str
    issued_count: int
    issued: Decimal
    fees: Decimal
    paid_count: int
    paid: Decimal
    bought_count: int
    bought: Decimal
    sold_count: int
    sold: Decimal
    cash_in: Decimal
    cash_out: Decimal
    # Of the closings, both positive.
    shortage: Decimal
    surplus: Decimal


class EmployeeActivity(BaseModel):
    """What one employee did in the branch. Without [currencies] they moved nothing."""

    user_id: int
    full_name: str
    is_active: bool
    closings: int
    currencies: list[EmployeeCurrencyActivity]


class IncomeStatement(BaseModel):
    """What was posted in the branch from [created_from] and before [created_to]."""

    branch_name: str
    created_from: datetime
    created_to: datetime
    revenue: list[AccountAmount]
    expenses: list[AccountAmount]
    total_revenue: Decimal
    total_expenses: Decimal
    net_result: Decimal


class PayrollSums(BaseModel):
    """In ILS. Pending are the hours that no manager approved yet."""

    approved_hours: Decimal
    pending_hours: Decimal
    approved_pay: Decimal
    pending_pay: Decimal
    total_pay: Decimal


class EmployeePayroll(PayrollSums):
    user_id: int
    full_name: str
    is_active: bool
    # The wage of today. Null for somebody who works in another branch now.
    hourly_wage_ils: Decimal | None
    sessions: int
    # Sessions without a check-out, and hours without a wage: not in the sums.
    under_review: int
    without_wage: int
    is_working: bool


class Payroll(PayrollSums):
    year: int
    month: int | None
    closes_at: time | None
    employees: list[EmployeePayroll]
