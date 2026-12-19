
from fastapi import APIRouter, Depends, HTTPException, status, Body
from sqlalchemy.orm import Session
from sqlalchemy.exc import SQLAlchemyError

from app.core.permissions import require_permission
from app.db.session import get_db
from app.models.user import User
from app.schemas.transfer import TransferCreate
from app.services import transfer_service as service


router = APIRouter(
    prefix="/transfers",
    tags=["Transfers"],
)


def handle_database_error(exc: SQLAlchemyError):
    original = getattr(exc, "orig", None)
    sqlstate = getattr(original, "sqlstate", None)

    if sqlstate == "42501":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not authorized to perform this operation",
        ) from exc

    if sqlstate == "23505":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This operation conflicts with an existing record",
        ) from exc

    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="The transfer operation could not be completed",
    ) from exc


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
)
def create_transfer(
    payload: TransferCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("issue_transfers")),
):
    try:
        return service.create_transfer(
            db=db,
            data=payload,
            current_user_id=current_user.user_id,
            current_branch_id=current_user.branch_id,
            receiving_branch_id=payload.receiving_branch_id,
        )
    except service.BranchUnavailable as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except SQLAlchemyError as exc:
        handle_database_error(exc)


@router.get("/reference/{reference}")
def get_transfer_by_reference(
    reference: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("issue_transfers")),
):
    result = service.find_transfer_by_reference(db, reference)

    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Transfer not found",
        )

    return result


@router.post("/qr/lookup")
def get_transfer_by_qr(
    qr_token: str = Body(embed=True),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("payout_transfers")),
):
    result = service.find_transfer_by_qr(db, qr_token)

    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Transfer not found or QR code expired",
        )

    return result


@router.post("/{transaction_id}/collect")
def collect_transfer(
    transaction_id: int,
    cashbox_id: int = Body(embed=True, gt=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("issue_transfers")),
):
    try:
        journal_entry_id = service.collect_transfer(
            db=db,
            transaction_id=transaction_id,
            cashbox_id=cashbox_id,
            current_user_id=current_user.user_id,
        )

        return {
            "message": "Transfer collected successfully",
            "transaction_id": transaction_id,
            "journal_entry_id": journal_entry_id,
        }

    except SQLAlchemyError as exc:
        handle_database_error(exc)


@router.post("/{transaction_id}/payout")
def payout_transfer(
    transaction_id: int,
    cashbox_id: int = Body(embed=True, gt=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("payout_transfers")),
):
    try:
        journal_entry_id = service.payout_transfer(
            db=db,
            transaction_id=transaction_id,
            cashbox_id=cashbox_id,
            current_user_id=current_user.user_id,
        )

        return {
            "message": "Transfer paid successfully",
            "transaction_id": transaction_id,
            "journal_entry_id": journal_entry_id,
        }

    except SQLAlchemyError as exc:
        handle_database_error(exc)
