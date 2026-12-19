"""Extend customers with protected document and audit metadata.

Revision ID: c3f8a91d2e40
Revises: 4f9d1c7a6b30
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "c3f8a91d2e40"
down_revision: Union[str, Sequence[str], None] = "4f9d1c7a6b30"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    connection = op.get_bind()
    duplicates = connection.execute(
        sa.text(
            """
            SELECT COUNT(*)
            FROM (
                SELECT document_type, upper(btrim(document_number))
                FROM customers
                WHERE document_type IS NOT NULL
                  AND document_number IS NOT NULL
                  AND btrim(document_number) <> ''
                GROUP BY document_type, upper(btrim(document_number))
                HAVING COUNT(*) > 1
            ) duplicate_documents
            """
        )
    ).scalar_one()
    if duplicates:
        raise RuntimeError(
            "Duplicate customer documents must be resolved before applying "
            "customer document uniqueness."
        )

    for column in ("can_view_customers", "can_manage_customers"):
        op.add_column(
            "users",
            sa.Column(
                column,
                sa.Boolean(),
                server_default=sa.false(),
                nullable=False,
            ),
        )

    op.add_column("customers", sa.Column("profession", sa.String(150)))
    op.add_column("customers", sa.Column("notes", sa.Text()))
    op.add_column("customers", sa.Column("branch_id", sa.Integer()))
    op.add_column("customers", sa.Column("created_by_user_id", sa.Integer()))
    op.add_column(
        "customers",
        sa.Column(
            "is_active",
            sa.Boolean(),
            server_default=sa.true(),
            nullable=False,
        ),
    )
    op.create_foreign_key(
        "fk_customers_branch",
        "customers",
        "branches",
        ["branch_id"],
        ["branch_id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_customers_created_by_user",
        "customers",
        "users",
        ["created_by_user_id"],
        ["user_id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_customers_branch_id", "customers", ["branch_id"])
    op.create_index(
        "ix_customers_created_by_user_id",
        "customers",
        ["created_by_user_id"],
    )
    op.create_index(
        "uq_customers_document_identity",
        "customers",
        ["document_type", sa.text("upper(trim(document_number))")],
        unique=True,
        postgresql_where=sa.text(
            "document_type IS NOT NULL AND document_number IS NOT NULL "
            "AND trim(document_number) <> ''"
        ),
    )
    op.create_table(
        "customer_audit_events",
        sa.Column(
            "event_id",
            sa.Integer(),
            sa.Identity(always=True),
            nullable=False,
        ),
        sa.Column("customer_id", sa.Integer(), nullable=True),
        sa.Column("actor_user_id", sa.Integer(), nullable=True),
        sa.Column("branch_id", sa.Integer(), nullable=True),
        sa.Column("event_type", sa.String(length=48), nullable=False),
        sa.Column(
            "changes",
            sa.JSON().with_variant(postgresql.JSONB(), "postgresql"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customers.customer_id"],
            ondelete="SET NULL",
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
        sa.PrimaryKeyConstraint("event_id"),
    )
    op.create_index(
        "ix_customer_audit_events_customer_id",
        "customer_audit_events",
        ["customer_id"],
    )
    op.create_index(
        "ix_customer_audit_events_actor_user_id",
        "customer_audit_events",
        ["actor_user_id"],
    )
    op.create_index(
        "ix_customer_audit_events_branch_id",
        "customer_audit_events",
        ["branch_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_customer_audit_events_branch_id",
        table_name="customer_audit_events",
    )
    op.drop_index(
        "ix_customer_audit_events_actor_user_id",
        table_name="customer_audit_events",
    )
    op.drop_index(
        "ix_customer_audit_events_customer_id",
        table_name="customer_audit_events",
    )
    op.drop_table("customer_audit_events")
    op.drop_index("uq_customers_document_identity", table_name="customers")
    op.drop_index("ix_customers_created_by_user_id", table_name="customers")
    op.drop_index("ix_customers_branch_id", table_name="customers")
    op.drop_constraint(
        "fk_customers_created_by_user",
        "customers",
        type_="foreignkey",
    )
    op.drop_constraint("fk_customers_branch", "customers", type_="foreignkey")
    op.drop_column("customers", "is_active")
    op.drop_column("customers", "created_by_user_id")
    op.drop_column("customers", "branch_id")
    op.drop_column("customers", "notes")
    op.drop_column("customers", "profession")
    op.drop_column("users", "can_manage_customers")
    op.drop_column("users", "can_view_customers")
