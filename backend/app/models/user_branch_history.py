from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Identity, Integer, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class UserBranchHistory(Base):
    __tablename__ = "user_branch_history"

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
    old_branch_id: Mapped[int | None] = mapped_column(
        ForeignKey("branches.branch_id", ondelete="RESTRICT"),
        nullable=True,
    )
    new_branch_id: Mapped[int] = mapped_column(
        ForeignKey("branches.branch_id", ondelete="RESTRICT"),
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
