"""An employee is also told when a manager records the opening balance of their cashbox

Like a deposit of owner capital (a8c4e6d2f719), the opening balance puts money into the
cashbox, but it has a function of its own, which told nobody. It now makes the same
notification. There is still none for the own cashbox, and none for a customer.

Downgrade keeps the notifications that were made.

Revision ID: d3f9b7e5a128
Revises: c2e8a6d4f917
Create Date: 2027-01-02
"""
import importlib.util
from pathlib import Path
from typing import Sequence, Union

from alembic import op


revision: str = "d3f9b7e5a128"
down_revision: Union[str, Sequence[str], None] = "c2e8a6d4f917"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


FUNCTION = "finex_api_post_opening_balance"
OLD = "            VALUES (v_movement, o_entry_id);\n"
NEW = OLD + "            PERFORM finex_private.notify_cashbox_deposit(v_movement);\n"


def _edit(old: str, new: str) -> None:
    """CREATE OR REPLACE keeps the owner, the grants and SECURITY DEFINER."""
    path = next(Path(__file__).parent.glob("c5e1f8a2d394_*.py"))
    spec = importlib.util.spec_from_file_location("finex_c5e1f8a2d394", path)
    helpers = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helpers)
    helpers._run(helpers._swap(helpers._definition(FUNCTION), old, new, FUNCTION))


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    _edit(OLD, NEW)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    _edit(NEW, OLD)
