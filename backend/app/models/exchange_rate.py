from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class ExchangeRate(Base):
    __tablename__ = "exchange_rates"

    rate_id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
    )

    base_currency_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("currencies.currency_id", name="fk_rate_base_currency"),
        nullable=False,
    )

    quote_currency_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("currencies.currency_id", name="fk_rate_quote_currency"),
        nullable=False,
    )

    buy_rate: Mapped[Decimal] = mapped_column(
        Numeric,
        nullable=False,
    )

    sell_rate: Mapped[Decimal] = mapped_column(
        Numeric,
        nullable=False,
    )

    # How far, in percent, the rate of one exchange may differ from these.
    margin_percent: Mapped[Decimal] = mapped_column(
        Numeric(4, 2),
        nullable=False,
        default=Decimal(0),
        server_default="0",
    )

    updated_by: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.user_id", name="fk_rate_updated_by"),
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
