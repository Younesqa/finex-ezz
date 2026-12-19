
import hashlib
import secrets

from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models.branch import Branch


TRANSFER_QR_EXPIRY_MINUTES = 15


class BranchUnavailable(Exception):
    pass


def create_transfer(
    db: Session,
    data,
    current_user_id: int,
    current_branch_id: int,
    receiving_branch_id: int,
) -> dict:
    """
    Create an outgoing transfer through the PostgreSQL
    financial function. The database owns all accounting operations.
    """

    raw_qr_token = secrets.token_urlsafe(32)

    qr_hash = hashlib.sha256(
        raw_qr_token.encode("utf-8")
    ).hexdigest()

    qr_expiry = (
        datetime.now(timezone.utc)
        + timedelta(minutes=TRANSFER_QR_EXPIRY_MINUTES)
    )

    try:
        branch_ids = sorted({current_branch_id, receiving_branch_id})
        branches = db.scalars(
            select(Branch)
            .where(Branch.branch_id.in_(branch_ids))
            .order_by(Branch.branch_id)
            .with_for_update()
        ).all()
        branches_by_id = {branch.branch_id: branch for branch in branches}
        source_branch = branches_by_id.get(current_branch_id)
        destination_branch = branches_by_id.get(receiving_branch_id)
        if source_branch is None or not source_branch.is_active:
            raise BranchUnavailable("The sending branch is inactive or unavailable")
        if destination_branch is None or not destination_branch.is_active:
            raise BranchUnavailable("The receiving branch is inactive or unavailable")

        transaction_id = db.execute(
            text("""
                SELECT public.finex_api_create_transfer(
                    :actor_id,
                    :branch_id,
                    :customer_id,
                    :beneficiary_id,
                    :currency_id,
                    :amount,
                    :fee,
                    :qr_hash,
                    :qr_expiry
                )
            """),
            {
                "actor_id": current_user_id,
                "branch_id": current_branch_id,
                "customer_id": data.customer_id,
                "beneficiary_id": data.beneficiary_id,
                "currency_id": data.currency_id,
                "amount": Decimal(data.amount),
                "fee": Decimal(data.fee_amount),
                "qr_hash": qr_hash,
                "qr_expiry": qr_expiry,
            },
        ).scalar_one()

        updated = db.execute(
            text("""
                UPDATE public.transfer_details
                SET receiving_branch_id = :receiving_branch_id
                WHERE transaction_id = :transaction_id
            """),
            {
                "receiving_branch_id": receiving_branch_id,
                "transaction_id": transaction_id,
            },
        )
        if updated.rowcount != 1:
            raise RuntimeError(
                "Transfer creation did not produce exactly one transfer detail"
            )

        db.commit()

        return {
            "transaction_id": transaction_id,
            "qr_token": raw_qr_token,
            "qr_expires_at": qr_expiry,
        }

    except Exception:
        db.rollback()
        raise


def find_transfer_by_reference(
    db: Session,
    reference: str,
) -> dict | None:
    result = db.execute(
        text("""
            SELECT *
            FROM public.find_transfer_by_reference(:reference)
        """),
        {"reference": reference},
    ).mappings().first()

    return dict(result) if result else None


def find_transfer_by_qr(
    db: Session,
    raw_qr_token: str,
) -> dict | None:
    qr_hash = hashlib.sha256(
        raw_qr_token.encode("utf-8")
    ).hexdigest()

    result = db.execute(
        text("""
            SELECT *
            FROM public.find_transfer_by_qr(:token_hash)
        """),
        {"token_hash": qr_hash},
    ).mappings().first()

    return dict(result) if result else None


def collect_transfer(
    db: Session,
    transaction_id: int,
    cashbox_id: int,
    current_user_id: int,
) -> int:
    try:
        journal_entry_id = db.execute(
            text("""
                SELECT public.finex_api_collect_transfer(
                    :actor_id,
                    :transaction_id,
                    :cashbox_id
                )
            """),
            {
                "actor_id": current_user_id,
                "transaction_id": transaction_id,
                "cashbox_id": cashbox_id,
            },
        ).scalar_one()

        db.commit()
        return journal_entry_id

    except Exception:
        db.rollback()
        raise


def payout_transfer(
    db: Session,
    transaction_id: int,
    cashbox_id: int,
    current_user_id: int,
) -> int:
    try:
        journal_entry_id = db.execute(
            text("""
                SELECT public.finex_api_payout_transfer(
                    :actor_id,
                    :transaction_id,
                    :cashbox_id
                )
            """),
            {
                "actor_id": current_user_id,
                "transaction_id": transaction_id,
                "cashbox_id": cashbox_id,
            },
        ).scalar_one()

        db.commit()
        return journal_entry_id

    except Exception:
        db.rollback()
        raise
