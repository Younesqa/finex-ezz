"""Merge the transfer idempotency and customer management branches

Both branches start at 7f2a9c1d4e60 and may already be applied independently,
so they are joined here instead of rewriting either branch's history.

Revision ID: b81e5d3f7a92
Revises: c3f8a91d2e40, add_idempotency_records_table
Create Date: 2026-12-21
"""
from typing import Sequence, Union


# revision identifiers, used by Alembic.
revision: str = "b81e5d3f7a92"
down_revision: Union[str, Sequence[str], None] = (
    "c3f8a91d2e40",
    "add_idempotency_records_table",
)
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
