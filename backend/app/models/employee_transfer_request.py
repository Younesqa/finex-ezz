from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Identity, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class EmployeeTransferRequest(Base):
    """Read only: PostgreSQL functions write it (migration b3d7e1f5a926)."""

    __tablename__ = "employee_transfer_requests"

    request_id: Mapped[int] = mapped_column(
        Integer, Identity(always=True), primary_key=True
    )
    user_id: Mapped[int] = mapped_column(ForeignKey("users.user_id", ondelete="RESTRICT"))
    from_branch_id: Mapped[int] = mapped_column(
        ForeignKey("branches.branch_id", ondelete="RESTRICT"), index=True
    )
    to_branch_id: Mapped[int] = mapped_column(
        ForeignKey("branches.branch_id", ondelete="RESTRICT"), index=True
    )
    reason: Mapped[str] = mapped_column(String(500))
    requested_by_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.user_id", ondelete="RESTRICT")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    status: Mapped[str] = mapped_column(String(16), server_default="pending")
    decided_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.user_id", ondelete="RESTRICT")
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
