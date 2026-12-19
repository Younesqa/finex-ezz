from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Currency(Base):
    __tablename__ = "currencies"

    currency_id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
    )

    currency_code: Mapped[str] = mapped_column(
        String(3),
        nullable=False,
    )

    currency_name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
    )

    currency_symbol: Mapped[str | None] = mapped_column(
        String(10),
        nullable=True,
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    exchange_priority: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )