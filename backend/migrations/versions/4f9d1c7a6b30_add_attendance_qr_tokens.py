"""Add expiring branch attendance QR tokens.

Revision ID: 4f9d1c7a6b30
Revises: 3ad8b71c29ef
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "4f9d1c7a6b30"
down_revision: Union[str, Sequence[str], None] = "3ad8b71c29ef"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "attendance_qr_tokens",
        sa.Column(
            "qr_token_id",
            sa.Integer(),
            sa.Identity(always=True),
            nullable=False,
        ),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("branch_id", sa.Integer(), nullable=False),
        sa.Column("created_by_user_id", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "expires_at > created_at",
            name="ck_attendance_qr_token_expiry",
        ),
        sa.ForeignKeyConstraint(
            ["branch_id"],
            ["branches.branch_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.user_id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("qr_token_id"),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_index(
        "ix_attendance_qr_tokens_branch_id",
        "attendance_qr_tokens",
        ["branch_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_attendance_qr_tokens_branch_id",
        table_name="attendance_qr_tokens",
    )
    op.drop_table("attendance_qr_tokens")
