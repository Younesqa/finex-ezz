"""Add idempotency_records table for transfer operations

Revision ID: add_idempotency_records_table
Revises: add_transfer_idempotency_key
Create Date: 2026-12-19
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "add_idempotency_records_table"
down_revision: Union[str, Sequence[str], None] = "add_transfer_idempotency_key"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Create idempotency_records table
    op.create_table(
        "idempotency_records",
        sa.Column("idempotency_key", sa.UUID(as_uuid=True), nullable=False),
        sa.Column("operation_type", sa.String(50), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("resource_id", sa.Integer(), nullable=True),  # NULL for create until transaction created
        sa.Column("request_hash", sa.String(64), nullable=False),  # SHA256 of canonical request
        sa.Column("response_status", sa.Integer(), nullable=True),
        sa.Column("response_body", sa.JSON(), nullable=True),  # Full response for replay
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("idempotency_key", "operation_type", name="pk_idempotency_records"),
    )
    
    # Index for user-based queries and cleanup
    op.create_index(
        "idx_idempotency_user_created",
        "idempotency_records",
        ["user_id", "created_at"],
    )
    
    # Index for resource-based lookups
    op.create_index(
        "idx_idempotency_resource",
        "idempotency_records",
        ["operation_type", "resource_id"],
    )


def downgrade() -> None:
    op.drop_index("idx_idempotency_resource", table_name="idempotency_records")
    op.drop_index("idx_idempotency_user_created", table_name="idempotency_records")
    op.drop_table("idempotency_records")

