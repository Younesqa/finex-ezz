from fastapi import APIRouter, Depends
from pydantic import AwareDatetime
from sqlalchemy.orm import Session

from app.core.permissions import require_permission
from app.db.session import get_db
from app.models.user import User
from app.schemas.report import BalanceSheet, IncomeStatement
from app.services import report_service as service

router = APIRouter(prefix="/api/reports", tags=["Reports"])

_reader = require_permission("view_financial_reports")


@router.get("/balance-sheet", response_model=BalanceSheet)
def get_balance_sheet(
    as_of: AwareDatetime | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(_reader),
):
    """The reader's own branch: everything posted before [as_of], by default until now."""
    return service.balance_sheet(db, actor_id=current_user.user_id, as_of=as_of)


@router.get("/income-statement", response_model=IncomeStatement)
def get_income_statement(
    created_from: AwareDatetime,
    created_to: AwareDatetime,
    db: Session = Depends(get_db),
    current_user: User = Depends(_reader),
):
    """The reader's own branch, from [created_from] and before [created_to]."""
    return service.income_statement(
        db,
        actor_id=current_user.user_id,
        created_from=created_from,
        created_to=created_to,
    )
