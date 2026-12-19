from decimal import Decimal, ROUND_HALF_UP
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session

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
        branch_id = current_user.branch_id

        # 2. Validate amount.
        if not amount.is_finite() or amount <= 0:
            raise HTTPException(400, "Invalid amount")

        if amount != amount.quantize(Decimal("0.01")):
            raise HTTPException(
                400,
                "Amount must have at most 2 decimal places",
            )

        # 3. Lock requests using the same idempotency key.
        db.execute(
            text("""
                SELECT pg_advisory_xact_lock(
                    hashtextextended(CAST(:key AS text), 0)
                )
            """),
            {"key": str(idempotency_key)},
        )

        # 4. Check previously processed request.
        existing = (
            db.execute(
                text("""
        SELECT
            ct.cashbox_transaction_id,
            ct.cashbox_id,
            ct.user_id,
            ct.transaction_id,
            ct.transaction_type,
            cb.currency_id,
            ct.amount,
            l.journal_entry_id,
            je.entry_status
        FROM cashbox_transactions ct
        JOIN cashboxes cb
            ON cb.cashbox_id = ct.cashbox_id
        LEFT JOIN cashbox_journal_links l
            ON l.cashbox_transaction_id =
               ct.cashbox_transaction_id
        LEFT JOIN journal_entries je
            ON je.entry_id = l.journal_entry_id
        WHERE ct.idempotency_key =
              CAST(:key AS UUID)
    """),
                {"key": str(idempotency_key)},
            )
            .mappings()
            .first()
        )

        if existing:
            if (
                existing["cashbox_id"] != cashbox_id
                or existing["user_id"] != user_id
                or existing["transaction_id"] is not None
                or existing["transaction_type"] != "deposit"
                or Decimal(existing["amount"]) != amount
            ):
                raise HTTPException(
                    409,
                    "Idempotency key reused with different data",
                )

            if (
                existing["journal_entry_id"] is None
                or existing["entry_status"] != "posted"
            ):
                raise HTTPException(
                    409,
                    "Previous deposit has incomplete accounting records",
                )

            result = {
                "cashbox_transaction_id": existing["cashbox_transaction_id"],
                "journal_entry_id": existing["journal_entry_id"],
                "amount": str(existing["amount"]),
                "currency_id": existing["currency_id"],
                "status": "already_processed",
            }

            db.commit()
            return result

        # 5. Validate cashbox belongs to authenticated user's branch.
        cashbox = (
            db.execute(
                text("""
                SELECT cashbox_id, branch_id, currency_id
                FROM cashboxes
                WHERE cashbox_id = :cashbox_id
                  AND branch_id = :branch_id
                  AND is_active IS TRUE
            """),
                {
                    "cashbox_id": cashbox_id,
                    "branch_id": branch_id,
                },
            )
            .mappings()
            .first()
        )

        if not cashbox:
            raise HTTPException(404, "Active cashbox not found")

        # 6. Get accounting valuation rate.
        rate = db.execute(
            text("""
                SELECT public.get_accounting_usd_rate(
                    :currency_id,
                    CURRENT_TIMESTAMP
                )
            """),
            {"currency_id": cashbox["currency_id"]},
        ).scalar_one()

        rate = Decimal(str(rate))

        if not rate.is_finite() or rate <= 0:
            raise HTTPException(
                400,
                "Invalid accounting valuation rate",
            )

        amount_usd = (amount * rate).quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP,
        )

        if amount_usd <= 0:
            raise HTTPException(
                400,
                "Amount is too small for USD accounting valuation",
            )

        # 7. Verify required accounting accounts.
        accounts = db.execute(text("""
                SELECT account_id, account_code
                FROM accounts
                WHERE account_code IN ('1100', '3100')
                  AND is_active IS TRUE
            """)).mappings().all()

        account_ids = {row["account_code"]: row["account_id"] for row in accounts}

        if "1100" not in account_ids or "3100" not in account_ids:
            raise HTTPException(
                500,
                "Required accounting accounts are unavailable",
            )

        # 8. Create draft journal entry.
        journal_id = db.execute(
            text("""
                INSERT INTO journal_entries (
                    entry_number,
                    branch_id,
                    transaction_id,
                    created_by,
                    description,
                    entry_status
                )
                VALUES (
                    :entry_number,
                    :branch_id,
                    NULL,
                    :created_by,
                    :description,
                    'draft'
                )
                RETURNING entry_id
            """),
            {
                "entry_number": f"CBX-{idempotency_key.hex.upper()}",
                "branch_id": branch_id,
                "created_by": user_id,
                "description": "Owner capital deposited into cashbox",
            },
        ).scalar_one()

        # 9. Debit: Cash in Cashboxes (1100).
        db.execute(
            text("""
                INSERT INTO journal_entry_lines (
                    entry_id,
                    account_id,
                    currency_id,
                    debit,
                    credit,
                    exchange_rate,
                    description,
                    debit_usd,
                    credit_usd
                )
                VALUES (
                    :entry_id,
                    :account_id,
                    :currency_id,
                    :amount,
                    0,
                    :rate,
                    :description,
                    :amount_usd,
                    0
                )
            """),
            {
                "entry_id": journal_id,
                "account_id": account_ids["1100"],
                "currency_id": cashbox["currency_id"],
                "amount": amount,
                "rate": rate,
                "description": "Cashbox deposit",
                "amount_usd": amount_usd,
            },
        )

        # 10. Credit: Owner Capital (3100).
        db.execute(
            text("""
                INSERT INTO journal_entry_lines (
                    entry_id,
                    account_id,
                    currency_id,
                    debit,
                    credit,
                    exchange_rate,
                    description,
                    debit_usd,
                    credit_usd
                )
                VALUES (
                    :entry_id,
                    :account_id,
                    :currency_id,
                    0,
                    :amount,
                    :rate,
                    :description,
                    0,
                    :amount_usd
                )
            """),
            {
                "entry_id": journal_id,
                "account_id": account_ids["3100"],
                "currency_id": cashbox["currency_id"],
                "amount": amount,
                "rate": rate,
                "description": "Owner capital",
                "amount_usd": amount_usd,
            },
        )

        # 11. Record cashbox movement using existing DB function.
        movement_id = db.execute(
            text("""
                SELECT public.record_cashbox_movement(
                    :cashbox_id,
                    :user_id,
                    'deposit',
                    :amount,
                    NULL,
                    CAST(:idempotency_key AS UUID),
                    :notes
                )
            """),
            {
                "cashbox_id": cashbox_id,
                "user_id": user_id,
                "amount": amount,
                "idempotency_key": str(idempotency_key),
                "notes": notes,
            },
        ).scalar_one()

        # 12. Link movement to journal.
        db.execute(
            text("""
                INSERT INTO cashbox_journal_links (
                    cashbox_transaction_id,
                    journal_entry_id
                )
                VALUES (:movement_id, :journal_id)
            """),
            {
                "movement_id": movement_id,
                "journal_id": journal_id,
            },
        )

        # 13. Post journal.
        result = db.execute(
            text("""
                UPDATE journal_entries
                SET entry_status = 'posted'
                WHERE entry_id = :journal_id
                  AND entry_status = 'draft'
            """),
            {"journal_id": journal_id},
        )

        if result.rowcount != 1:
            raise HTTPException(
                409,
                "Could not post accounting journal",
            )

        # 14. Commit everything atomically.
        db.commit()

        return {
            "cashbox_transaction_id": movement_id,
            "journal_entry_id": journal_id,
            "amount": str(amount),
            "currency_id": cashbox["currency_id"],
            "status": "posted",
        }

    except HTTPException:
        db.rollback()
        raise

    except Exception:
        db.rollback()
        raise
