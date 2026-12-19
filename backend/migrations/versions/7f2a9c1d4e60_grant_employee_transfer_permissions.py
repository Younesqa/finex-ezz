"""Grant transfer permissions to existing employee accounts.

Revision ID: 7f2a9c1d4e60
Revises: 2c6a9c5e1b74
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "7f2a9c1d4e60"
down_revision: Union[str, Sequence[str], None] = "2c6a9c5e1b74"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        sa.text(
            """
            UPDATE users
            SET can_issue_transfers = TRUE,
                can_payout_transfers = TRUE
            WHERE role = 'employee'
            """
        )
    )


def downgrade() -> None:
    # Do not silently revoke permissions that may have changed after rollout.
    pass
