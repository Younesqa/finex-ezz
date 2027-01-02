"""The financial statements of the reader's own branch.

The rules are in finex_api_branch_accounts() of migration a7c4e1f9b268: it takes the reader
only with the proof, checks the permission and chooses the branch. So does
finex_api_employee_activity() of c8e5a2f7d941 for managers.
"""

from datetime import datetime, timezone
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.db_actor import act_as
from app.core.db_errors import business_error

UNDEFINED_FUNCTION = "42883"


def balance_sheet(db: Session, *, actor_id: int, as_of: datetime | None = None) -> dict:
    as_of = as_of or datetime.now(timezone.utc)
    branch_name, accounts = _accounts(db, actor_id, None, as_of)
    total = {kind: _total(rows) for kind, rows in accounts.items()}
    result = total["revenue"] - total["expense"]
    equity = total["equity"] + result
    return {
        "branch_name": branch_name,
        "as_of": as_of,
        "assets": accounts["asset"],
        "liabilities": accounts["liability"],
        "equity": accounts["equity"],
        "accumulated_result": result,
        "total_assets": total["asset"],
        "total_liabilities": total["liability"],
        "total_equity": equity,
        "difference": total["asset"] - total["liability"] - equity,
    }


def employee_activity(
    db: Session, *, actor_id: int, created_from: datetime, created_to: datetime
) -> list:
    _check_period(created_from, created_to)
    try:
        act_as(db, actor_id)
        return db.execute(
            text("""
                SELECT * FROM public.finex_api_employee_activity(
                    :actor_id, CAST(:start AS timestamptz), CAST(:end AS timestamptz))
            """),
            {"actor_id": actor_id, "start": created_from, "end": created_to},
        ).mappings().all()
    except DBAPIError as error:
        raise _translated(db, error) from error


def income_statement(
    db: Session, *, actor_id: int, created_from: datetime, created_to: datetime
) -> dict:
    _check_period(created_from, created_to)
    branch_name, accounts = _accounts(db, actor_id, created_from, created_to)
    revenue, expenses = _total(accounts["revenue"]), _total(accounts["expense"])
    return {
        "branch_name": branch_name,
        "created_from": created_from,
        "created_to": created_to,
        "revenue": accounts["revenue"],
        "expenses": accounts["expense"],
        "total_revenue": revenue,
        "total_expenses": expenses,
        "net_result": revenue - expenses,
    }


def _check_period(created_from: datetime, created_to: datetime) -> None:
    if created_from >= created_to:
        raise HTTPException(400, "يجب ألا يكون تاريخ البداية بعد تاريخ النهاية.")


def _translated(db: Session, error: DBAPIError) -> Exception:
    db.rollback()
    if getattr(error.orig, "sqlstate", None) == UNDEFINED_FUNCTION:
        return HTTPException(503, "القوائم المالية غير مفعّلة على الخادم بعد.")
    return business_error(
        error, forbidden="You do not have permission to view financial reports"
    ) or error


def _total(rows: list) -> Decimal:
    return sum((row["amount_usd"] for row in rows), Decimal("0.0000"))


def _accounts(
    db: Session, actor_id: int, start: datetime | None, end: datetime
) -> tuple[str, dict[str, list]]:
    """The branch, and its accounts by type. One statement, so one state of the books."""
    try:
        act_as(db, actor_id)
        rows = db.execute(
            text("""
                SELECT * FROM public.finex_api_branch_accounts(
                    :actor_id, CAST(:start AS timestamptz), CAST(:end AS timestamptz))
            """),
            {"actor_id": actor_id, "start": start, "end": end},
        ).mappings().all()
    except DBAPIError as error:
        raise _translated(db, error) from error
    accounts = {
        kind: [row for row in rows if row["account_type"] == kind]
        for kind in ("asset", "liability", "equity", "revenue", "expense")
    }
    return rows[0]["branch_name"], accounts
