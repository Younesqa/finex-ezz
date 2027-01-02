from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Date, DateTime, ForeignKey, Identity, Integer, Numeric, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class AiPrediction(Base):
    """Which way the rate of a pair is expected to move until [target_date]."""

    __tablename__ = "ai_predictions"

    prediction_id: Mapped[int] = mapped_column(Integer, Identity(always=True), primary_key=True)
    base_currency_id: Mapped[int] = mapped_column(ForeignKey("currencies.currency_id"))
    quote_currency_id: Mapped[int] = mapped_column(ForeignKey("currencies.currency_id"))
    prediction_days: Mapped[int] = mapped_column(Integer)
    predicted_direction: Mapped[str] = mapped_column(String(20))
    # In percent, from 0 to 100.
    confidence_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    model_name: Mapped[str | None] = mapped_column(String(100))
    explanation: Mapped[str | None] = mapped_column(Text)
    predicted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    target_date: Mapped[date] = mapped_column(Date)
