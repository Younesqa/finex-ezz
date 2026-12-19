"""Add employee profile, permission and history data.

Revision ID: 2c6a9c5e1b74
Revises: 91f2c4a8d7e1
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "2c6a9c5e1b74"
down_revision: Union[str, Sequence[str], None] = "91f2c4a8d7e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_EMPLOYEE_PERMISSIONS = (
    "can_manage_branches",
    "can_manage_users",
    "can_manage_system_settings",
    "can_trade_currency",
    "can_issue_transfers",
    "can_payout_transfers",
    "can_view_financial_reports",
    "can_manage_cashboxes",
    "can_view_customer_documents",
)


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("full_name_en", sa.String(length=150), nullable=True),
    )
    op.add_column(
        "users",
        sa.Column("identity_number", sa.String(length=9), nullable=True),
    )
    op.add_column(
        "users",
        sa.Column("id_image_key", sa.String(length=64), nullable=True),
    )
    op.add_column("users", sa.Column("address", sa.Text(), nullable=True))
    op.add_column(
        "users",
        sa.Column("hourly_wage_ils", sa.Numeric(12, 2), nullable=True),
    )
    op.add_column(
        "users",
        sa.Column("created_by_user_id", sa.Integer(), nullable=True),
    )
    for permission in _EMPLOYEE_PERMISSIONS:
        op.add_column(
            "users",
            sa.Column(
                permission,
                sa.Boolean(),
                server_default=sa.false(),
                nullable=False,
            ),
        )

    op.create_foreign_key(
        "fk_users_created_by_user",
        "users",
        "users",
        ["created_by_user_id"],
        ["user_id"],
        ondelete="SET NULL",
    )
    op.create_check_constraint(
        "ck_users_hourly_wage_nonnegative",
        "users",
        "hourly_wage_ils IS NULL OR hourly_wage_ils >= 0",
    )
    op.create_index(
        "uq_users_identity_number",
        "users",
        ["identity_number"],
        unique=True,
        postgresql_where=sa.text("identity_number IS NOT NULL"),
    )

    op.create_table(
        "user_branch_history",
        sa.Column(
            "history_id",
            sa.Integer(),
            sa.Identity(always=True),
            nullable=False,
        ),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("old_branch_id", sa.Integer(), nullable=True),
        sa.Column("new_branch_id", sa.Integer(), nullable=False),
        sa.Column(
            "effective_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("changed_by_user_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(
            ["changed_by_user_id"],
            ["users.user_id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["new_branch_id"],
            ["branches.branch_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["old_branch_id"],
            ["branches.branch_id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.user_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("history_id"),
    )
    op.create_index(
        "ix_user_branch_history_user_id",
        "user_branch_history",
        ["user_id"],
    )
    op.execute(
        sa.text(
            """
            INSERT INTO user_branch_history
                (user_id, old_branch_id, new_branch_id, effective_at)
            SELECT user_id, NULL, branch_id, COALESCE(created_at, CURRENT_TIMESTAMP)
            FROM users
            """
        )
    )

    op.create_table(
        "user_wage_history",
        sa.Column(
            "history_id",
            sa.Integer(),
            sa.Identity(always=True),
            nullable=False,
        ),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("old_wage_ils", sa.Numeric(12, 2), nullable=True),
        sa.Column("new_wage_ils", sa.Numeric(12, 2), nullable=False),
        sa.Column(
            "effective_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("changed_by_user_id", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "new_wage_ils >= 0",
            name="ck_user_wage_history_new_nonnegative",
        ),
        sa.CheckConstraint(
            "old_wage_ils IS NULL OR old_wage_ils >= 0",
            name="ck_user_wage_history_old_nonnegative",
        ),
        sa.ForeignKeyConstraint(
            ["changed_by_user_id"],
            ["users.user_id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.user_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("history_id"),
    )
    op.create_index(
        "ix_user_wage_history_user_id",
        "user_wage_history",
        ["user_id"],
    )

    op.create_table(
        "user_audit_events",
        sa.Column(
            "event_id",
            sa.Integer(),
            sa.Identity(always=True),
            nullable=False,
        ),
        sa.Column("event_type", sa.String(length=48), nullable=False),
        sa.Column("actor_user_id", sa.Integer(), nullable=True),
        sa.Column("target_user_id", sa.Integer(), nullable=True),
        sa.Column("branch_id", sa.Integer(), nullable=True),
        sa.Column("ip_address", sa.String(length=64), nullable=True),
        sa.Column(
            "changes",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"],
            ["users.user_id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["branch_id"],
            ["branches.branch_id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["target_user_id"],
            ["users.user_id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("event_id"),
    )
    op.create_index(
        "ix_user_audit_events_actor_user_id",
        "user_audit_events",
        ["actor_user_id"],
    )
    op.create_index(
        "ix_user_audit_events_target_user_id",
        "user_audit_events",
        ["target_user_id"],
    )
    op.create_index(
        "ix_user_audit_events_branch_id",
        "user_audit_events",
        ["branch_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_user_audit_events_branch_id",
        table_name="user_audit_events",
    )
    op.drop_index(
        "ix_user_audit_events_target_user_id",
        table_name="user_audit_events",
    )
    op.drop_index(
        "ix_user_audit_events_actor_user_id",
        table_name="user_audit_events",
    )
    op.drop_table("user_audit_events")
    op.drop_index(
        "ix_user_wage_history_user_id",
        table_name="user_wage_history",
    )
    op.drop_table("user_wage_history")
    op.drop_index(
        "ix_user_branch_history_user_id",
        table_name="user_branch_history",
    )
    op.drop_table("user_branch_history")

    op.drop_index("uq_users_identity_number", table_name="users")
    op.drop_constraint(
        "ck_users_hourly_wage_nonnegative",
        "users",
        type_="check",
    )
    op.drop_constraint("fk_users_created_by_user", "users", type_="foreignkey")
    for permission in reversed(_EMPLOYEE_PERMISSIONS):
        op.drop_column("users", permission)
    op.drop_column("users", "created_by_user_id")
    op.drop_column("users", "hourly_wage_ils")
    op.drop_column("users", "address")
    op.drop_column("users", "id_image_key")
    op.drop_column("users", "identity_number")
    op.drop_column("users", "full_name_en")
