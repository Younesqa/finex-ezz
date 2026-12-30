from datetime import datetime
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.db_actor import act_as
from app.core.db_errors import business_error
from app.models.user import User


def deposit_owner_capital(
    db: Session,
    current_user: User,
    cashbox_id: int,
    amount: Decimal,
    idempotency_key: UUID,
    notes: str | None = None,
):
    """
    Deposit owner capital into a cashbox.

    Debit:  1100 - Cash in Cashboxes
    Credit: 3100 - Owner Capital

    The service owns the complete database transaction.
    """

    try:
        # 1. Validate authenticated user.
        if not current_user.is_active:
            raise HTTPException(403, "Inactive user")

        user_id = current_user.user_id

        # 2. Validate amount.
        if not amount.is_finite() or amount <= 0:
            raise HTTPException(400, "Invalid amount")

        if amount != amount.quantize(Decimal("0.01")):
            raise HTTPException(
                400,
                "Amount must have at most 2 decimal places",
            )

        # 3. The database function demands the proof of the user, locks the key and
        # replays or posts the deposit.
        act_as(db, user_id)
        row = (
            db.execute(
                text("""
                    SELECT o_movement_id, o_entry_id, o_currency_id, o_already_processed
                    FROM public.finex_api_deposit_owner_capital(
                        :user_id,
                        :cashbox_id,
                        :amount,
                        CAST(:idempotency_key AS UUID),
                        :notes
                    )
                """),
                {
                    "user_id": user_id,
                    "cashbox_id": cashbox_id,
                    "amount": amount,
                    "idempotency_key": str(idempotency_key),
                    "notes": notes,
                },
            )
            .mappings()
            .one()
        )

        db.commit()

        return {
            "cashbox_transaction_id": row["o_movement_id"],
            "journal_entry_id": row["o_entry_id"],
            "amount": str(amount),
            "currency_id": row["o_currency_id"],
            "status": "already_processed" if row["o_already_processed"] else "posted",
        }

    except DBAPIError as error:
        db.rollback()
        translated = business_error(
            error, forbidden="Not authorized to deposit owner capital"
        )
        if translated is None:
            raise
        raise translated from error

    except HTTPException:
        db.rollback()
        raise

    except Exception:
        db.rollback()
        raise


def list_employee_cashboxes(
    db: Session,
    *,
    actor_id: int,
    whole_branch: bool = False,
) -> list[dict]:
    """The actor's own cashbox, or for a manager every cashbox in the own branch.

    The database takes actor_id only with its proof and decides what may be read.
    """
    rows = _read(
        db,
        "SELECT * FROM public.finex_api_list_cashboxes(:actor_id, :whole_branch)",
        {"actor_id": actor_id, "whole_branch": whole_branch},
    )
    employee_fields = ("user_id", "full_name", "is_active", "branch_id", "branch_name")
    cashboxes: dict[int, dict] = {}
    for row in rows:
        cashbox = cashboxes.setdefault(
            row["user_id"],
            {**{name: row[name] for name in employee_fields}, "balances": []},
        )
        cashbox["balances"].append(
            {name: value for name, value in row.items() if name not in employee_fields}
        )
    return list(cashboxes.values())


def get_cashbox_statement(
    db: Session,
    *,
    actor_id: int,
    user_id: int,
    currency_code: str | None = None,
    created_from: datetime | None = None,
    created_to: datetime | None = None,
    skip: int = 0,
    limit: int = 50,
) -> dict | None:
    """Movements and totals per currency of one employee's cashbox.

    The own statement covers every branch the employee has worked in. A manager gets
    what the employee did in the manager's branch, or None when that is nothing.
    """
    report = _read(
        db,
        """
            SELECT * FROM public.finex_api_cashbox_statement(
                :actor_id, :user_id, :currency_code, CAST(:created_from AS timestamptz),
                CAST(:created_to AS timestamptz), :skip, :limit)
        """,
        {
            "actor_id": actor_id,
            "user_id": user_id,
            "currency_code": currency_code,
            "created_from": created_from,
            "created_to": created_to,
            "skip": skip,
            "limit": limit,
        },
    )[0]
    if not report["currencies"]:
        return None
    return {
        "user_id": user_id,
        "full_name": report["currencies"][0]["full_name"],
        "currencies": report["currencies"],
        "movements": report["movements"] or [],
        "movement_count": sum(c["movement_count"] for c in report["currencies"]),
    }


def _read(db: Session, sql: str, params: dict) -> list:
    try:
        act_as(db, params["actor_id"])
        return db.execute(text(sql), params).mappings().all()
    except DBAPIError as error:
        db.rollback()
        translated = business_error(
            error,
            forbidden="You do not have permission to access another employee's cashbox",
        )
        if translated is None:
            raise
        raise translated from error
