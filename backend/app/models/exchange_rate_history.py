from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class ExchangeRateHistory(Base):
    __tablename__ = "exchange_rate_history"

    history_id: Mapped[int] = mapped_column(
        BigInteger,
        primary_key=True,
        autoincrement=True,
    )

    rate_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("exchange_rates.rate_id"),
        nullable=False,
    )

    base_currency_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("currencies.currency_id"),
        nullable=False,
    )

    quote_currency_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("currencies.currency_id"),
        nullable=False,
    )

    old_buy_rate: Mapped[Decimal | None] = mapped_column(
        Numeric,
        nullable=True,
    )

    old_sell_rate: Mapped[Decimal | None] = mapped_column(
        Numeric,
        nullable=True,
    )

    new_buy_rate: Mapped[Decimal] = mapped_column(
        Numeric,
        nullable=False,
    )

    new_sell_rate: Mapped[Decimal] = mapped_column(
        Numeric,
        nullable=False,
    )

    old_margin_percent: Mapped[Decimal | None] = mapped_column(Numeric(4, 2))
    new_margin_percent: Mapped[Decimal | None] = mapped_column(Numeric(4, 2))

    changed_by: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.user_id"),
        nullable=False,
    )

    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    change_type: Mapped[str] = mapped_column(
        String,
        nullable=False,
    )
