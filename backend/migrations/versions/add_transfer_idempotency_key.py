"""Add idempotency_key to transfer_details

Revision ID: add_transfer_idempotency_key
Revises: 7f2a9c1d4e60
Create Date: 2026-12-19
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "add_transfer_idempotency_key"
down_revision: Union[str, Sequence[str], None] = "7f2a9c1d4e60"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Add idempotency_key column to transfer_details
    op.add_column(
        "transfer_details",
        sa.Column("idempotency_key", sa.UUID(as_uuid=True), nullable=True),
    )
    # Create unique index for idempotency key (only for non-null values)
    op.create_index(
        "uq_transfer_details_idempotency_key",
        "transfer_details",
        ["idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_transfer_details_idempotency_key", table_name="transfer_details")
    op.drop_column("transfer_details", "idempotency_key")
