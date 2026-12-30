from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.db_errors import business_error
from app.core.dependencies import get_current_user
from app.core.permissions import require_exchange_rate_manager
from app.db.session import get_db
from app.models.user import User
from app.schemas.exchange_rate import (
    ExchangeRateCreate,
    ExchangeRateUpdate,
    ExchangeRateResponse,
    ExchangeRateHistoryResponse,
)
from app.services import exchange_rate_service as service
from app.services.exchange_rate_service import ExchangeRateConflictError


router = APIRouter(
    prefix="/exchange-rates",
    tags=["Exchange Rates"],
)


@router.get("", response_model=list[ExchangeRateResponse])
def list_exchange_rates(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return service.list_exchange_rates(db)


@router.get("/{rate_id}", response_model=ExchangeRateResponse)
def get_exchange_rate(
    rate_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    result = service.get_exchange_rate(db, rate_id)

    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Exchange rate not found",
        )

    return result


@router.post(
    "",
    response_model=ExchangeRateResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_exchange_rate(
    payload: ExchangeRateCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_exchange_rate_manager),
):
    try:
        return service.create_exchange_rate(
            db=db,
            data=payload,
            current_user_id=current_user.user_id,
        )
    except ExchangeRateConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    except DBAPIError as exc:
        # The database accepts a pair in one direction only (exchange_priority).
        refusal = business_error(exc, forbidden="Not authorized to set exchange rates")
        if refusal is None:
            raise
        raise refusal from exc


@router.patch("/{rate_id}", response_model=ExchangeRateResponse)
def update_exchange_rate(
    rate_id: int,
    payload: ExchangeRateUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_exchange_rate_manager),
):
    try:
        result = service.update_exchange_rate(
            db=db,
            rate_id=rate_id,
            data=payload,
            current_user_id=current_user.user_id,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Exchange rate not found",
        )

    return result


@router.get(
    "/{rate_id}/history",
    response_model=list[ExchangeRateHistoryResponse],
)
def get_exchange_rate_history(
    rate_id: int,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if service.get_exchange_rate(db, rate_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Exchange rate not found",
        )

    return service.list_exchange_rate_history(
        db,
        rate_id,
        skip=skip,
        limit=limit,
    )
