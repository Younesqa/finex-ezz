from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.db_actor import act_as
from app.models.auth_audit_event import AuthAuditEvent
from app.models.branch import Branch
from app.models.transaction import Transaction
from app.models.transfer_detail import TransferDetail
from app.models.user import User


_OPEN_TRANSACTION_STATUSES = ("pending", "processing")
_OPEN_PAYOUT_STATUSES = ("pending", "processing")


def serialize_branch(db: Session, branch: Branch) -> dict:
    creator = (
        db.get(User, branch.created_by_user_id)
        if branch.created_by_user_id is not None
        else None
    )
    return {
        "branch_id": branch.branch_id,
        "branch_name": branch.branch_name,
        "location": branch.location,
        "phone": branch.phone,
        "email": branch.email,
        "is_active": branch.is_active,
        "created_at": branch.created_at,
        "created_by_user_id": branch.created_by_user_id,
        "created_by_name": creator.full_name if creator else None,
        "created_by_username": creator.username if creator else None,
    }


def list_branches(
    db: Session,
    *,
    active: bool | None,
    include_inactive: bool,
) -> list[dict]:
    statement = select(Branch).order_by(Branch.branch_id)
    if active is not None:
        statement = statement.where(Branch.is_active.is_(active))
    elif not include_inactive:
        statement = statement.where(Branch.is_active.is_(True))

    return [serialize_branch(db, branch) for branch in db.scalars(statement).all()]


def get_branch(db: Session, branch_id: int) -> Branch | None:
    return db.get(Branch, branch_id)


def create_branch(
    db: Session,
    *,
    values: dict,
    actor: User,
    ip_address: str | None,
) -> dict:
    branch = Branch(
        **values,
        created_by_user_id=actor.user_id,
    )
    act_as(db, actor.user_id)
    db.add(branch)
    try:
        db.flush()
        db.add(
            AuthAuditEvent(
                event_type="branch_created",
                actor_user_id=actor.user_id,
                branch_id=branch.branch_id,
                ip_address=ip_address,
            )
        )
        db.commit()
        db.refresh(branch)
        return serialize_branch(db, branch)
    except Exception:
        db.rollback()
        raise


def update_branch(
    db: Session,
    *,
    branch: Branch,
    changes: dict,
    actor: User,
    ip_address: str | None,
) -> dict:
    changed = {
        key: value
        for key, value in changes.items()
        if getattr(branch, key) != value
    }
    if not changed:
        return serialize_branch(db, branch)

    act_as(db, actor.user_id)
    try:
        for key, value in changed.items():
            setattr(branch, key, value)
        db.add(
            AuthAuditEvent(
                event_type="branch_updated",
                actor_user_id=actor.user_id,
                branch_id=branch.branch_id,
                ip_address=ip_address,
            )
        )
        db.commit()
        db.refresh(branch)
        return serialize_branch(db, branch)
    except Exception:
        db.rollback()
        raise


def branch_has_open_operations(db: Session, branch_id: int) -> bool:
    pending_transfer = db.scalar(
        select(TransferDetail.transfer_id)
        .where(
            TransferDetail.payout_status.in_(_OPEN_PAYOUT_STATUSES),
            or_(
                TransferDetail.sending_branch_id == branch_id,
                TransferDetail.receiving_branch_id == branch_id,
                TransferDetail.payout_branch_id == branch_id,
            ),
        )
        .limit(1)
    )
    if pending_transfer is not None:
        return True

    pending_transaction = db.scalar(
        select(Transaction.transaction_id)
        .where(
            Transaction.branch_id == branch_id,
            Transaction.transaction_status.in_(_OPEN_TRANSACTION_STATUSES),
        )
        .limit(1)
    )
    if pending_transaction is not None:
        return True

    return bool(db.scalar(select(func.finex_api_branch_has_cash(branch_id))))


def update_branch_status(
    db: Session,
    *,
    branch: Branch,
    is_active: bool,
    actor: User,
    ip_address: str | None,
) -> dict:
    if branch.is_active == is_active:
        return serialize_branch(db, branch)

    # The database tells nobody else whether a branch still has cash.
    act_as(db, actor.user_id)
    if not is_active and branch_has_open_operations(db, branch.branch_id):
        raise ValueError(
            "Cannot deactivate a branch with pending transactions, "
            "unpaid transfers, or unsettled cashbox balances"
        )

    try:
        branch.is_active = is_active
        db.add(
            AuthAuditEvent(
                event_type="branch_activated" if is_active else "branch_deactivated",
                actor_user_id=actor.user_id,
                branch_id=branch.branch_id,
                ip_address=ip_address,
            )
        )
        db.commit()
        db.refresh(branch)
        return serialize_branch(db, branch)
    except Exception:
        db.rollback()
        raise

