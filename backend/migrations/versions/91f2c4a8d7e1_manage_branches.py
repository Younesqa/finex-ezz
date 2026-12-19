"""Add branch management fields.

Revision ID: 91f2c4a8d7e1
Revises: 4d7b91ac62f0
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "91f2c4a8d7e1"
down_revision: Union[str, Sequence[str], None] = "4d7b91ac62f0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    connection = op.get_bind()
    missing_required_fields = connection.execute(
        sa.text(
            """
            SELECT COUNT(*)
            FROM branches
            WHERE location IS NULL OR btrim(location) = ''
               OR phone IS NULL OR btrim(phone) = ''
            """
        )
    ).scalar_one()
    if missing_required_fields:
        raise RuntimeError(
            "Branches with missing location or phone must be corrected "
            "before applying branch management"
        )

    op.add_column(
        "branches",
        sa.Column("email", sa.String(length=254), nullable=True),
    )
    op.add_column(
        "branches",
        sa.Column(
            "is_active",
            sa.Boolean(),
            server_default=sa.true(),
            nullable=False,
        ),
    )
    op.add_column(
        "branches",
        sa.Column("created_by_user_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "fk_branches_created_by_user",
        "branches",
        "users",
        ["created_by_user_id"],
        ["user_id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "idx_branches_active_name",
        "branches",
        ["is_active", "branch_name"],
    )
    op.add_column(
        "transfer_details",
        sa.Column("receiving_branch_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "fk_transfer_details_receiving_branch",
        "transfer_details",
        "branches",
        ["receiving_branch_id"],
        ["branch_id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "idx_transfer_details_receiving_branch_status",
        "transfer_details",
        ["receiving_branch_id", "payout_status"],
    )

    op.execute(
        sa.text(
            "UPDATE branches SET created_at = CURRENT_TIMESTAMP "
            "WHERE created_at IS NULL"
        )
    )
    op.alter_column(
        "branches",
        "location",
        existing_type=sa.String(length=255),
        nullable=False,
    )
    op.alter_column(
        "branches",
        "phone",
        existing_type=sa.String(length=20),
        nullable=False,
    )
    op.alter_column(
        "branches",
        "created_at",
        existing_type=sa.DateTime(timezone=True),
        nullable=False,
    )


def downgrade() -> None:
    op.drop_index(
        "idx_transfer_details_receiving_branch_status",
        table_name="transfer_details",
    )
    op.drop_constraint(
        "fk_transfer_details_receiving_branch",
        "transfer_details",
        type_="foreignkey",
    )
    op.drop_column("transfer_details", "receiving_branch_id")
    op.alter_column(
        "branches",
        "created_at",
        existing_type=sa.DateTime(timezone=True),
        nullable=True,
    )
    op.alter_column(
        "branches",
        "phone",
        existing_type=sa.String(length=20),
        nullable=True,
    )
    op.alter_column(
        "branches",
        "location",
        existing_type=sa.String(length=255),
        nullable=True,
    )
    op.drop_index("idx_branches_active_name", table_name="branches")
    op.drop_constraint(
        "fk_branches_created_by_user",
        "branches",
        type_="foreignkey",
    )
    op.drop_column("branches", "created_by_user_id")
    op.drop_column("branches", "is_active")
    op.drop_column("branches", "email")
