from fastapi import APIRouter, Depends, Path, status
from sqlalchemy.orm import Session

from app.core.permissions import require_authenticated, require_manager
from app.db.session import get_db
from app.models.user import User
from app.schemas.valuation_rate import ValuationRateCreate, ValuationRates
from app.services import valuation_rate_service as service


# Every user sees the own branch; its manager changes its rates. The database checks both.
router = APIRouter(prefix="/valuation-rates", tags=["Accounting Valuation Rates"])


@router.get("", response_model=ValuationRates)
def list_valuation_rates(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_authenticated),
):
    """Which currencies the own branch may use, and at which rates."""
    return service.list_rates(db, actor_id=current_user.user_id)


@router.post("", response_model=ValuationRates, status_code=status.HTTP_201_CREATED)
def add_valuation_rate(
    payload: ValuationRateCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    service.add_rate(db, actor_id=current_user.user_id, **payload.model_dump())
    return service.list_rates(db, actor_id=current_user.user_id)


@router.post("/{valuation_id}/cancel", response_model=ValuationRates)
def cancel_valuation_rate(
    valuation_id: int = Path(gt=0),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_manager),
):
    """Withdraw a rate that is not in force yet. Used rates stay as they are."""
    service.cancel_rate(db, actor_id=current_user.user_id, valuation_id=valuation_id)
    return service.list_rates(db, actor_id=current_user.user_id)
