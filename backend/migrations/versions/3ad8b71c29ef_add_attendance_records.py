"""Add persistent employee attendance records.

Revision ID: 3ad8b71c29ef
Revises: 7f2a9c1d4e60
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "3ad8b71c29ef"
down_revision: Union[str, Sequence[str], None] = "7f2a9c1d4e60"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "attendance_records",
        sa.Column(
            "attendance_id",
            sa.Integer(),
            sa.Identity(always=True),
            nullable=False,
        ),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("branch_id", sa.Integer(), nullable=False),
        sa.Column(
            "checked_in_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("checked_out_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("actual_hours", sa.Numeric(8, 2), nullable=True),
        sa.Column("approved_hours", sa.Numeric(8, 2), nullable=True),
        sa.Column("approved_by_user_id", sa.Integer(), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "checked_out_at IS NULL OR checked_out_at > checked_in_at",
            name="ck_attendance_checkout_after_checkin",
        ),
        sa.CheckConstraint(
            "actual_hours IS NULL OR actual_hours >= 0",
            name="ck_attendance_actual_hours_nonnegative",
        ),
        sa.CheckConstraint(
            "approved_hours IS NULL OR approved_hours >= 0",
            name="ck_attendance_approved_hours_nonnegative",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.user_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["branch_id"],
            ["branches.branch_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["approved_by_user_id"],
            ["users.user_id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("attendance_id"),
    )
    op.create_index(
        "uq_attendance_open_user",
        "attendance_records",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("checked_out_at IS NULL"),
        sqlite_where=sa.text("checked_out_at IS NULL"),
    )
    op.create_index(
        "ix_attendance_branch_checked_in",
        "attendance_records",
        ["branch_id", "checked_in_at"],
    )
    op.create_index(
        "ix_attendance_user_checked_in",
        "attendance_records",
        ["user_id", "checked_in_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_attendance_user_checked_in",
        table_name="attendance_records",
    )
    op.drop_index(
        "ix_attendance_branch_checked_in",
        table_name="attendance_records",
    )
    op.drop_index(
        "uq_attendance_open_user",
        table_name="attendance_records",
    )
    op.drop_table("attendance_records")
