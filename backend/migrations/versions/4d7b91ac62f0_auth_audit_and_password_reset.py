"""Add authentication audit, password reset requests, and forced changes.

Revision ID: 4d7b91ac62f0
Revises: a94e381cb622
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "4d7b91ac62f0"
down_revision: Union[str, Sequence[str], None] = "a94e381cb622"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "must_change_password",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
    )

    op.create_table(
        "auth_audit_events",
        sa.Column("event_id", sa.Integer(), primary_key=True),
        sa.Column("event_type", sa.String(length=48), nullable=False),
        sa.Column("username_hash", sa.String(length=64), nullable=True),
        sa.Column("ip_address", sa.String(length=64), nullable=True),
        sa.Column(
            "actor_user_id",
            sa.Integer(),
            sa.ForeignKey("users.user_id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "target_user_id",
            sa.Integer(),
            sa.ForeignKey("users.user_id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "branch_id",
            sa.Integer(),
            sa.ForeignKey("branches.branch_id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index(
        "idx_auth_audit_username_event_time",
        "auth_audit_events",
        ["username_hash", "event_type", "created_at"],
    )
    op.create_index(
        "idx_auth_audit_ip_event_time",
        "auth_audit_events",
        ["ip_address", "event_type", "created_at"],
    )
    op.create_index(
        "idx_auth_audit_branch_time",
        "auth_audit_events",
        ["branch_id", "created_at"],
    )

    op.create_table(
        "password_reset_requests",
        sa.Column("request_id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.user_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "branch_id",
            sa.Integer(),
            sa.ForeignKey("branches.branch_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default="pending",
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "resolved_by_user_id",
            sa.Integer(),
            sa.ForeignKey("users.user_id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'completed', 'expired')",
            name="chk_password_reset_request_status",
        ),
    )
    op.create_index(
        "idx_password_reset_branch_status_created",
        "password_reset_requests",
        ["branch_id", "status", "created_at"],
    )
    op.create_index(
        "idx_password_reset_user_status",
        "password_reset_requests",
        ["user_id", "status"],
    )
    op.create_index(
        "uq_password_reset_pending_user",
        "password_reset_requests",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("status = 'pending'"),
        sqlite_where=sa.text("status = 'pending'"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_password_reset_pending_user",
        table_name="password_reset_requests",
    )
    op.drop_index(
        "idx_password_reset_user_status",
        table_name="password_reset_requests",
    )
    op.drop_index(
        "idx_password_reset_branch_status_created",
        table_name="password_reset_requests",
    )
    op.drop_table("password_reset_requests")

    op.drop_index(
        "idx_auth_audit_branch_time",
        table_name="auth_audit_events",
    )
    op.drop_index(
        "idx_auth_audit_ip_event_time",
        table_name="auth_audit_events",
    )
    op.drop_index(
        "idx_auth_audit_username_event_time",
        table_name="auth_audit_events",
    )
    op.drop_table("auth_audit_events")
    op.drop_column("users", "must_change_password")
