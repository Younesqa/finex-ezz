from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from sqlalchemy.orm import Session

from app.core.permissions import require_manager, require_permission
from app.db.session import get_db
from app.models.user import User
from app.schemas.payout_authorization import (
    PayoutAuthorizationApproval,
    PayoutAuthorizationCreate,
    PayoutAuthorizationRejection,
    PayoutAuthorizationResponse,
    PayoutAuthorizationStatus,
)
from app.services import payout_authorization_service as service


router = APIRouter(prefix="/api/payout-authorizations", tags=["Payout authorizations"])

_AuthorizationId = Path(gt=0, le=2**31 - 1)


@contextmanager
def _http_errors() -> Iterator[None]:
    try:
        yield
    except service.AuthorizationNotFound as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    except service.AuthorizationForbidden as error:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "لا تملك صلاحية تنفيذ هذه العملية."
        ) from error
    except service.AuthorizationConflict as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error


@router.post(
    "", response_model=PayoutAuthorizationResponse, status_code=status.HTTP_201_CREATED
)
def request_authorization(
    payload: PayoutAuthorizationCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("payout_transfers")),
):
    """Ask the receiving branch of a transfer to let the own branch pay it."""
    with _http_errors():
        return service.request_authorization(
            db, actor=current_user, **payload.model_dump()
        )


@router.get("", response_model=list[PayoutAuthorizationResponse])
def list_authorizations(
    status: PayoutAuthorizationStatus | None = None,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("payout_transfers")),
):
    with _http_errors():
        return service.list_authorizations(
            db, actor=current_user, status=status, skip=skip, limit=limit
        )


@router.get("/{authorization_id}", response_model=PayoutAuthorizationResponse)
def get_authorization(
    authorization_id: int = _AuthorizationId,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("payout_transfers")),
):
    with _http_errors():
        return service.get_authorization(
            db, actor=current_user, authorization_id=authorization_id
        )


@router.post("/{authorization_id}/approve", response_model=PayoutAuthorizationResponse)
def approve_authorization(
    payload: PayoutAuthorizationApproval | None = None,
    authorization_id: int = _AuthorizationId,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    """For 24 hours and one payout, at the branch that asked."""
    with _http_errors():
        return service.decide_authorization(
            db,
            actor=current_user,
            authorization_id=authorization_id,
            approve=True,
            reason=payload.reason if payload else None,
        )


@router.post("/{authorization_id}/reject", response_model=PayoutAuthorizationResponse)
def reject_authorization(
    payload: PayoutAuthorizationRejection,
    authorization_id: int = _AuthorizationId,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    with _http_errors():
        return service.decide_authorization(
            db,
            actor=current_user,
            authorization_id=authorization_id,
            approve=False,
            reason=payload.reason,
        )
