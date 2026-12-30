from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.core.permissions import require_manager, require_permission
from app.db.session import get_db
from app.models.user import User
from app.schemas.cashbox import (
    CashboxMovementResponse,
    CashboxStatement,
    EmployeeCashbox,
    OwnerCapitalDepositRequest,
)
from app.services import cashbox_service as service
from app.services.cashbox_service import deposit_owner_capital

router = APIRouter(tags=["Cashboxes"])


def _cashbox_not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, "Cashbox not found")


@router.get("/cashboxes/balances", response_model=EmployeeCashbox)
def get_my_cashbox(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """The signed-in employee's own cashbox."""
    cashboxes = service.list_employee_cashboxes(db, actor_id=current_user.user_id)
    if not cashboxes:
        raise _cashbox_not_found()
    return cashboxes[0]


@router.get("/cashboxes/employees", response_model=list[EmployeeCashbox])
def list_employee_cashboxes(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    """Cashboxes of the employees in the manager's own branch."""
    return service.list_employee_cashboxes(
        db, actor_id=current_user.user_id, whole_branch=True
    )


@router.get("/cashboxes/statement", response_model=CashboxStatement)
def get_cashbox_statement(
    user_id: int | None = Query(default=None, gt=0),
    currency_code: Literal["USD", "ILS", "JOD", "EUR"] | None = None,
    created_from: datetime | None = None,
    created_to: datetime | None = None,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Own movements, or for a manager those of an employee in the same branch."""
    statement = service.get_cashbox_statement(
        db,
        actor_id=current_user.user_id,
        user_id=user_id or current_user.user_id,
        currency_code=currency_code,
        created_from=created_from,
        created_to=created_to,
        skip=skip,
        limit=limit,
    )
    if statement is None:
        raise _cashbox_not_found()
    return statement


@router.post(
    "/cashboxes/deposits/owner-capital",
    response_model=CashboxMovementResponse,
)
def create_owner_capital_deposit(
    payload: OwnerCapitalDepositRequest,
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("manage_cashboxes")),
):
    result = deposit_owner_capital(
        db=db,
        current_user=current_user,
        cashbox_id=payload.cashbox_id,
        amount=payload.amount,
        idempotency_key=payload.idempotency_key,
        notes=payload.notes,
    )

    return {
        "cashbox_transaction_id": result["cashbox_transaction_id"],
        "journal_entry_id": result["journal_entry_id"],
        "amount": result["amount"],
        "currency_id": result["currency_id"],
        "status": result["status"],
    }
