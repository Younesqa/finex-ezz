from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class AttendanceRecord(Base):
    __tablename__ = "attendance_records"
    __table_args__ = (
        CheckConstraint(
            "checked_out_at IS NULL OR checked_out_at > checked_in_at",
            name="ck_attendance_checkout_after_checkin",
        ),
        CheckConstraint(
            "actual_hours IS NULL OR actual_hours >= 0",
            name="ck_attendance_actual_hours_nonnegative",
        ),
        CheckConstraint(
            "approved_hours IS NULL OR approved_hours >= 0",
            name="ck_attendance_approved_hours_nonnegative",
        ),
        Index(
            "uq_attendance_open_user",
            "user_id",
            unique=True,
            postgresql_where=text("status = 'open'"),
            sqlite_where=text("status = 'open'"),
        ),
        CheckConstraint(
            "status IN ('open', 'closed', 'needs_review')",
            name="ck_attendance_status",
        ),
        CheckConstraint(
            "(status = 'closed') = (checked_out_at IS NOT NULL)",
            name="ck_attendance_closed_has_checkout",
        ),
        UniqueConstraint(
            "attendance_id",
            "user_id",
            "branch_id",
            name="uq_attendance_id_user_branch",
        ),
        Index("ix_attendance_branch_checked_in", "branch_id", "checked_in_at"),
        Index("ix_attendance_user_checked_in", "user_id", "checked_in_at"),
    )

    attendance_id: Mapped[int] = mapped_column(
        Integer,
        Identity(always=True),
        primary_key=True,
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.user_id", ondelete="RESTRICT"),
        nullable=False,
    )
    branch_id: Mapped[int] = mapped_column(
        ForeignKey("branches.branch_id", ondelete="RESTRICT"),
        nullable=False,
    )
    checked_in_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    checked_out_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    actual_hours: Mapped[Decimal | None] = mapped_column(
        Numeric(8, 2),
        nullable=True,
    )
    approved_hours: Mapped[Decimal | None] = mapped_column(
        Numeric(8, 2),
        nullable=True,
    )
    approved_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
    )
    approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    # open, closed or needs_review: an open session that lasted too long.
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="open",
        server_default="open",
    )
    approval_status: Mapped[str | None] = mapped_column(
        String(20),
        Computed(
            "CASE WHEN approved_hours IS NULL THEN 'pending' ELSE 'approved' END",
            persisted=True,
        ),
    )
    # The pay frozen at approval. A database trigger fills it; the API account cannot.
    hourly_rate: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    pay_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    currency_code: Mapped[str | None] = mapped_column(String(3), nullable=True)
