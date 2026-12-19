from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class AuthAuditEvent(Base):
    __tablename__ = "auth_audit_events"

    __table_args__ = (
        Index(
            "idx_auth_audit_username_event_time",
            "username_hash",
            "event_type",
            "created_at",
        ),
        Index(
            "idx_auth_audit_ip_event_time",
            "ip_address",
            "event_type",
            "created_at",
        ),
        Index(
            "idx_auth_audit_branch_time",
            "branch_id",
            "created_at",
        ),
    )

    event_id: Mapped[int] = mapped_column(Integer, primary_key=True)

    event_type: Mapped[str] = mapped_column(String(48), nullable=False)

    username_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)

    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)

    actor_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
    )

    target_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
    )

    branch_id: Mapped[int | None] = mapped_column(
        ForeignKey("branches.branch_id", ondelete="SET NULL"),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
