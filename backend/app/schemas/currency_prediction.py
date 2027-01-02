from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel


class CurrencyPredictionResponse(BaseModel):
    pair: str  # base/quote, for example USD/ILS
    days: Literal[1, 2]
    direction: Literal["up", "down", "stable"]
    confidence: float | None  # from 0 to 1
    explanation: str | None
    target_date: date
    predicted_at: datetime
