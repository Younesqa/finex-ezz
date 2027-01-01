from fastapi import APIRouter, Depends, Path, Query, status
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.core.permissions import require_manager
from app.db.session import get_db
from app.models.user import User
from app.schemas.cashbox_closing import (
    CashboxClose,
    ClosingDecision,
    ClosingStatus,
    ClosingView,
    ShiftView,
)
from app.services import cashbox_closing_service as service

router = APIRouter(prefix="/cashboxes", tags=["Cashbox closings"])

ClosingId = Path(gt=0, le=2**31 - 1)


@router.get("/shift", response_model=ShiftView)
def get_shift(
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
):
    """Whether the own cashbox is open, and what moved since it was opened."""
    return service.get_shift(db, actor_id=current_user.user_id)


@router.get("/closings", response_model=list[ClosingView])
def list_closings(
    status: ClosingStatus | None = None,
    before_id: int | None = Query(default=None, gt=0, le=2**31 - 1),
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Of the branch for a manager, for an employee the own ones."""
    return service.list_closings(
        db, actor_id=current_user.user_id, status=status, before_id=before_id, limit=limit
    )


@router.post("/closings", response_model=ClosingView, status_code=status.HTTP_201_CREATED)
def close_cashbox(
    payload: CashboxClose,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Closed at once if the cash agrees; an employee's difference waits for a manager."""
    return service.close(db, actor_id=current_user.user_id, **payload.model_dump())


@router.post("/closings/{closing_id}/decision", response_model=ClosingView)
def decide_closing(
    payload: ClosingDecision,
    closing_id: int = ClosingId,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    """The approval posts the differences."""
    return service.decide(
        db, actor_id=current_user.user_id, closing_id=closing_id,
        approve=payload.decision == "approve", reason=payload.reason,
    )


@router.post("/closings/{closing_id}/cancel", response_model=ClosingView)
def cancel_closing(
    closing_id: int = ClosingId,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Only the own one, and only while it waits."""
    return service.cancel(db, actor_id=current_user.user_id, closing_id=closing_id)


@router.post("/closings/{closing_id}/reopen", response_model=ShiftView)
def open_shift(
    closing_id: int = ClosingId,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Begins the next shift of the own cashbox after this closing."""
    return service.open_shift(db, actor_id=current_user.user_id, closing_id=closing_id)
