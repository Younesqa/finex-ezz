"""The approved source of journal entries holds for the old entries too

c4a7e2b95d18 added chk_journal_entry_source NOT VALID, because an old draft broke it. New
entries were checked from then on, the older ones never. On the development database the draft
was removed and the constraint validated by hand; no revision said so.

This validates it. No row is changed. Where it is already valid nothing happens. An entry
without an approved source stops the upgrade, with the name of the constraint, and has to be
reviewed by a person first.

Downgrade changes nothing: PostgreSQL cannot take a validation back, and c4a7e2b95d18 allows
a validated constraint as well.

Revision ID: a9c4f7e1d358
Revises: d6a2f8b4c917
Create Date: 2026-12-28
"""
from typing import Sequence, Union

from alembic import op


revision: str = "a9c4f7e1d358"
down_revision: Union[str, Sequence[str], None] = "d6a2f8b4c917"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    op.execute("ALTER TABLE public.journal_entries VALIDATE CONSTRAINT chk_journal_entry_source")


def downgrade() -> None:
    pass
