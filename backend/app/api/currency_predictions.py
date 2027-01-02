from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.db.session import get_db
from app.models.user import User
from app.schemas.currency_prediction import CurrencyPredictionResponse
from app.services import currency_prediction_service as service


router = APIRouter(prefix="/currency-predictions", tags=["Currency Predictions"])


@router.get("", response_model=list[CurrencyPredictionResponse])
def list_currency_predictions(
    db: Session = Depends(get_db),
    _current_user: User = Depends(get_current_user),
):
    """Every pair that has a rate, for 1 and 2 days. The first call of a day takes longer."""
    try:
        return service.current_predictions(db)
    except service.PredictionsUnavailable as error:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(error)) from error
