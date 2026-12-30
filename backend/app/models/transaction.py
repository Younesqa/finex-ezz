from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    Numeric,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Transaction(Base):
    __tablename__ = "transactions"
    __table_args__ = (
        # A customer of the same branch, and a beneficiary of that customer.
        ForeignKeyConstraint(
            ["customer_id", "branch_id"],
            ["customers.customer_id", "customers.branch_id"],
            name="fk_transaction_customer_branch",
        ),
        ForeignKeyConstraint(
            ["beneficiary_id", "customer_id"],
            ["beneficiaries.beneficiary_id", "beneficiaries.customer_id"],
            name="fk_transaction_beneficiary_customer",
        ),
        CheckConstraint(
            "beneficiary_id IS NULL OR customer_id IS NOT NULL",
            name="chk_transaction_beneficiary_customer",
        ),
    )

    transaction_id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
    )

    branch_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("branches.branch_id", name="fk_transaction_branch"),
        nullable=False,
    )

    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.user_id", name="fk_transaction_user"),
        nullable=False,
    )

    customer_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("customers.customer_id", name="fk_transaction_customer"),
        nullable=True,
    )

    beneficiary_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("beneficiaries.beneficiary_id", name="fk_transaction_beneficiary"),
        nullable=True,
    )

    transaction_type: Mapped[str] = mapped_column(
        String,
        nullable=False,
    )

    from_currency_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("currencies.currency_id", name="fk_transaction_from_currency"),
        nullable=False,
    )

    to_currency_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("currencies.currency_id", name="fk_transaction_to_currency"),
        nullable=False,
    )

    amount: Mapped[Decimal] = mapped_column(
        Numeric,
        nullable=False,
    )

    exchange_rate: Mapped[Decimal | None] = mapped_column(
        Numeric,
        nullable=True,
    )

    converted_amount: Mapped[Decimal | None] = mapped_column(
        Numeric,
        nullable=True,
    )

    transaction_status: Mapped[str] = mapped_column(
        String,
        nullable=False,
        server_default=text("'pending'"),
    )

    notes: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    transaction_category: Mapped[str | None] = mapped_column(
        String,
        nullable=True,
        server_default=text("'quick'"),
    )

    transfer_reference: Mapped[str | None] = mapped_column(
        String,
        nullable=True,
    )

    qr_token_hash: Mapped[str | None] = mapped_column(
        String,
        nullable=True,
    )

    qr_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    invoice_number: Mapped[str | None] = mapped_column(
        String,
        nullable=True,
    )

    invoice_issued_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    amount_usd: Mapped[Decimal | None] = mapped_column(
        Numeric,
        nullable=True,
    )

    usd_conversion_rate: Mapped[Decimal | None] = mapped_column(
        Numeric,
        nullable=True,
    )

    customer_verification_required: Mapped[bool | None] = mapped_column(
        Boolean,
        nullable=True,
    )
