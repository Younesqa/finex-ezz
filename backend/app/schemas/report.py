from datetime import datetime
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
