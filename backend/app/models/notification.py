from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Identity, Integer, String, Text, func
from sqlalchemy import UniqueConstraint, false
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Notification(Base):
    """Written only by triggers of the events (migration b7e2d9f4c581). The API changes
    the read state."""

    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint("user_id", "event_key", name="uq_notifications_event"),
    )

    notification_id: Mapped[int] = mapped_column(
        Integer, Identity(always=True), primary_key=True
    )
    user_id: Mapped[int] = mapped_column(ForeignKey("users.user_id"))
    transaction_id: Mapped[int | None] = mapped_column(
        ForeignKey("transactions.transaction_id")
    )
    title: Mapped[str] = mapped_column(String(200))
    message: Mapped[str] = mapped_column(Text)
    notification_type: Mapped[str] = mapped_column(String(30), server_default="general")
    is_read: Mapped[bool] = mapped_column(Boolean, server_default=false())
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The user's branch at the time of the event; elsewhere the row is out of sight.
    branch_id: Mapped[int] = mapped_column(Integer)
    for_managers: Mapped[bool] = mapped_column(Boolean, server_default=false())
    event_key: Mapped[str] = mapped_column(String(100))
    # What to open: the kind of record and its number.
    action_type: Mapped[str | None] = mapped_column(String(30))
    action_id: Mapped[int | None] = mapped_column(Integer)
