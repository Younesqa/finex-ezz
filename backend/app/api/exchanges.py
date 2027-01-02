from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Query, status
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.api.transfers import idempotency_conflict
from app.core.db_errors import business_error
from app.core.dependencies import get_current_user
from app.core.permissions import require_manager, require_permission
from app.db.session import get_db
from app.models.user import User
from app.schemas.exchange import (
    ExchangeCreate,
    ExchangeDecision,
    ExchangeOptions,
    ExchangeResponse,
    ExchangeStatus,
)
from app.schemas.transfer import CancelRequest
from app.services import exchange_service as service
from app.services.transfer_service import IdempotencyConflict


router = APIRouter(prefix="/exchanges", tags=["Currency exchange"])
_trader = require_permission("trade_currency")


@contextmanager
def _http_errors() -> Iterator[None]:
    try:
        yield
    except service.ExchangeNotFound as error:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "عملية الصرافة غير موجودة."
        ) from error
    except service.ExchangeForbidden as error:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "لا تملك صلاحية تنفيذ هذه العملية."
        ) from error
    except service.ExchangeRefused as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error
    except IdempotencyConflict as error:
        raise idempotency_conflict(error) from error


@router.get("/options", response_model=ExchangeOptions)
def get_options(
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
):
    """Currencies, the managers' rates and the value that needs an approval."""
    return service.get_options(db, actor=current_user)


@router.get("", response_model=list[ExchangeResponse])
def list_exchanges(
    status: ExchangeStatus | None = None,
    skip: int = Query(default=0, ge=0, le=2**31 - 1),
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(_trader),
):
    return service.list_exchanges(
        db, actor=current_user, status=status, skip=skip, limit=limit
    )


@router.post("", response_model=ExchangeResponse, status_code=status.HTTP_201_CREATED)
def create_exchange(
    payload: ExchangeCreate,
    idempotency_key: UUID = Header(alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    current_user: User = Depends(_trader),
):
    with _http_errors():
        return service.create_exchange(
            db, actor=current_user, data=payload, idempotency_key=idempotency_key
        )


@router.post("/{transaction_id}/decision", response_model=ExchangeResponse)
def decide_exchange(
    payload: ExchangeDecision,
    transaction_id: int = Path(gt=0, le=2**31 - 1),
    db: Session = Depends(get_db),
    current_user: User = Depends(_trader),
):
    """approve and reject: a manager of the branch. cancel: whoever asked."""
    with _http_errors():
        return service.decide_exchange(
            db, actor=current_user, transaction_id=transaction_id, **payload.model_dump()
        )


@router.post("/{transaction_id}/cancellation", response_model=ExchangeResponse)
def cancel_exchange(
    payload: CancelRequest,
    transaction_id: int = Path(gt=0, le=2**31 - 1),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    """Takes a completed exchange back on its own day: both amounts return, at its rate."""
    try:
        return service.cancel_exchange(
            db, actor=current_user, transaction_id=transaction_id, reason=payload.reason
        )
    except DBAPIError as exc:
        refusal = business_error(exc, forbidden="لا يلغي عمليات الصرافة إلا مدير الفرع.")
        raise refusal or exc from exc
