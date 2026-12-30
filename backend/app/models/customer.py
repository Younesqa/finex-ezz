from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Customer(Base):
    __tablename__ = "customers"
    __table_args__ = (
        # The target of the composite key of transactions.
        UniqueConstraint("customer_id", "branch_id", name="uq_customers_id_branch"),
        Index(
            "uq_customers_branch_document_identity",
            "branch_id",
            "document_type",
            func.upper(func.trim(text("document_number"))),
            unique=True,
            postgresql_where=text(
                "document_type IS NOT NULL AND document_number IS NOT NULL "
                "AND trim(document_number) <> ''"
            ),
            sqlite_where=text(
                "document_type IS NOT NULL AND document_number IS NOT NULL "
                "AND trim(document_number) <> ''"
            ),
        ),
    )

    customer_id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
    )

    full_name_ar: Mapped[str] = mapped_column(String(200), nullable=True)
    full_name_en: Mapped[str | None] = mapped_column(String(200), nullable=True)
    street: Mapped[str | None] = mapped_column(String(200), nullable=True)
    city: Mapped[str | None] = mapped_column(String(100), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(30), nullable=True)
    country: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
        server_default="Palestine",
    )
    work_sector: Mapped[str | None] = mapped_column(String(150), nullable=True)
    customer_status: Mapped[str | None] = mapped_column(String(50), nullable=True)
    document_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    document_number: Mapped[str | None] = mapped_column(String(50), nullable=True)
    document_image_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    profession: Mapped[str | None] = mapped_column(String(150), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    branch_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("branches.branch_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    created_by_user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
    )
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        server_default=func.now(),
    )

    @property
    def has_document_image(self) -> bool:
        return bool(self.document_image_path)
