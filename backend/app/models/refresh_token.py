
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class RefreshToken(Base):
    __tablename__ = "auth_refresh_tokens"

    __table_args__ = (
        ForeignKeyConstraint(
            ["session_id", "user_id"],
            ["auth_sessions.session_id", "auth_sessions.user_id"],
            name="fk_auth_refresh_tokens_session_user",
            ondelete="CASCADE",
        ),
        Index(
            "idx_auth_refresh_tokens_session",
            "session_id",
        ),
    )

    token_id: Mapped[int] = mapped_column(
        BigInteger,
        primary_key=True,
        autoincrement=True,
    )

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.user_id", ondelete="CASCADE"),
        nullable=False,
    )

    session_id: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
    )

    token_hash: Mapped[str] = mapped_column(
        String,
        unique=True,
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    replaced_by_token_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("auth_refresh_tokens.token_id"),
        nullable=True,
    )
