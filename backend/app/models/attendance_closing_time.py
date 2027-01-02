from datetime import datetime, time

from sqlalchemy import DateTime, ForeignKey, Time
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class AttendanceClosingTime(Base):
    """When open sessions of a branch end, in the time of Hebron. Only
    finex_api_set_closing_time() writes it."""

    __tablename__ = "attendance_closing_times"

    branch_id: Mapped[int] = mapped_column(
        ForeignKey("branches.branch_id"), primary_key=True
    )
    closes_at: Mapped[time] = mapped_column(Time)
    updated_by: Mapped[int] = mapped_column(ForeignKey("users.user_id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
