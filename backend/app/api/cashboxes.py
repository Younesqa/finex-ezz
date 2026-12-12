from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.core.dependencies import get_current_user
from app.models.cashbox import Cashbox
from app.models.currency import Currency

router = APIRouter(tags=["Cashboxes"])


@router.get("/cashboxes/balances")
def get_cashbox_balances(
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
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