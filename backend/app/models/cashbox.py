from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Numeric, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Cashbox(Base):
    __tablename__ = "cashboxes"

    cashbox_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    branch_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("branches.branch_id"), nullable=False
    )
    # Owner of an employee cashbox; NULL for a cashbox of the whole branch.
    user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.user_id"), nullable=True
    )
    currency_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("currencies.currency_id"), nullable=False
    )
    balance: Mapped[float] = mapped_column(Numeric(18, 2), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False)
    created_at: Mapped[DateTime] = mapped_column(DateTime, nullable=False)
    updated_at: Mapped[DateTime] = mapped_column(DateTime, nullable=False)