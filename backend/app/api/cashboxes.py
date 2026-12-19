from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.permissions import require_permission
from app.db.session import get_db
from app.models.cashbox import Cashbox
from app.models.currency import Currency
from app.schemas.cashbox import (
    OwnerCapitalDepositRequest,
    CashboxMovementResponse,
)
from app.services.cashbox_service import deposit_owner_capital

router = APIRouter(tags=["Cashboxes"])


@router.get("/cashboxes/balances")
def get_cashbox_balances(
    db: Session = Depends(get_db),
    current_user=Depends(require_permission("manage_cashboxes")),
):
    statement = (
        select(
            Cashbox.cashbox_id,
            Cashbox.currency_id,
            Currency.currency_code,
            Currency.currency_name,
            Currency.currency_symbol,
            Cashbox.balance,
        )
        .join(Currency, Cashbox.currency_id == Currency.currency_id)
        .where(
            Cashbox.branch_id == current_user.branch_id,
            Cashbox.is_active.is_(True),
            Currency.is_active.is_(True),
        )
        .order_by(Currency.exchange_priority)
    )

    results = db.execute(statement).mappings().all()

    return {
        "branch_id": current_user.branch_id,
        "balances": [dict(row) for row in results],
    }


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
