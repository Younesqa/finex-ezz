from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    DateTime,
    ForeignKey,
    BigInteger,
    Integer,
    Index,
    Numeric,
    String,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class TransferDetail(Base):
    __tablename__ = "transfer_details"

    __table_args__ = (
        Index(
            "idx_transfer_details_receiving_branch_status",
            "receiving_branch_id",
            "payout_status",
        ),
    )

    transfer_id: Mapped[int] = mapped_column(
        BigInteger,
        primary_key=True,
        autoincrement=True,
    )

    transaction_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("transactions.transaction_id"),
        nullable=False,
        unique=True,
    )

    fee_amount: Mapped[Decimal] = mapped_column(
        Numeric,
        nullable=False,
        server_default=text("0"),
    )

    fee_currency_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("currencies.currency_id"),
        nullable=True,
    )

    sending_branch_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("branches.branch_id"),
        nullable=False,
    )

    receiving_branch_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("branches.branch_id"),
        nullable=True,
    )

    payout_branch_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("branches.branch_id"),
        nullable=True,
    )

    payout_cashbox_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("cashboxes.cashbox_id"),
        nullable=True,
    )

    payout_user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.user_id"),
        nullable=True,
    )

    payout_status: Mapped[str] = mapped_column(
        String,
        nullable=False,
        server_default=text("'pending'"),
    )

    paid_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    idempotency_key: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        nullable=True,
        unique=True,
    )
