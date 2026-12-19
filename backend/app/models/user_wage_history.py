from datetime import datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Identity, Integer, Numeric, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class UserWageHistory(Base):
    __tablename__ = "user_wage_history"
    __table_args__ = (
        CheckConstraint("new_wage_ils >= 0", name="ck_user_wage_history_new_nonnegative"),
        CheckConstraint(
            "old_wage_ils IS NULL OR old_wage_ils >= 0",
            name="ck_user_wage_history_old_nonnegative",
        ),
    )

    history_id: Mapped[int] = mapped_column(
        Integer,
        Identity(always=True),
        primary_key=True,
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.user_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    old_wage_ils: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 2),
        nullable=True,
    )
    new_wage_ils: Mapped[Decimal] = mapped_column(
        Numeric(12, 2),
        nullable=False,
    )
    effective_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    changed_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
    )
