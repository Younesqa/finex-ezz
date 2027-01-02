from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Identity,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class AttendanceEvent(Base):
    """An accepted scan. The database refuses to change or delete it."""

    __tablename__ = "attendance_events"
    __table_args__ = (
        CheckConstraint(
            "event_type IN ('check_in', 'check_out')",
            name="ck_attendance_event_type",
        ),
        CheckConstraint("qr_window > 0", name="ck_attendance_event_qr_window"),
        ForeignKeyConstraint(
            ["attendance_record_id", "user_id", "branch_id"],
            [
                "attendance_records.attendance_id",
                "attendance_records.user_id",
                "attendance_records.branch_id",
            ],
            name="fk_attendance_event_record",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "client_request_id", name="uq_attendance_event_client_request"
        ),
        UniqueConstraint("user_id", "qr_window", name="uq_attendance_event_user_window"),
        UniqueConstraint(
            "attendance_record_id",
            "event_type",
            name="uq_attendance_event_record_type",
        ),
    )

    event_id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        Identity(always=True),
        primary_key=True,
    )
    attendance_record_id: Mapped[int] = mapped_column(Integer, nullable=False)
    user_id: Mapped[int] = mapped_column(Integer, nullable=False)
    branch_id: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String(20), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
    # Number of the QR period: epoch seconds // QR_PERIOD_SECONDS.
    qr_window: Mapped[int] = mapped_column(BigInteger, nullable=False)
    client_request_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
