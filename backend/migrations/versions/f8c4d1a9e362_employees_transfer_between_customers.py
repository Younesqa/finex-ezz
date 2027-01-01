"""Employees too move an amount from the account of a customer to that of another one

As with the other vouchers of customers, every employee serves the customers of the own
branch. Nobody can give more than they have, so no debt arises. Only a manager voids it.

Revision ID: f8c4d1a9e362
Revises: e5b3c8d7f261
Create Date: 2027-01-02
"""
import importlib.util
from pathlib import Path
from typing import Sequence, Union

from alembic import op


revision: str = "f8c4d1a9e362"
down_revision: Union[str, Sequence[str], None] = "e5b3c8d7f261"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


MANAGERS = """        SELECT u.branch_id INTO v_branch FROM public.users u
        WHERE u.user_id = p_actor_id AND u.role = 'manager';
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Only a manager moves balances of customers' USING ERRCODE = '42501';
        END IF;
"""
EVERYBODY = """        -- Every employee serves the customers of the own branch (EMPLOYEE_PERMISSIONS).
        SELECT u.branch_id INTO v_branch FROM public.users u WHERE u.user_id = p_actor_id;
"""


def _edit(old: str, new: str) -> None:
    """CREATE OR REPLACE keeps the owner, the grants and SECURITY DEFINER."""
    path = next(Path(__file__).parent.glob("c5e1f8a2d394_*.py"))
    spec = importlib.util.spec_from_file_location("finex_c5e1f8a2d394", path)
    helpers = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helpers)
    function = "finex_api_post_customer_transfer"
    op.execute("SET LOCAL lock_timeout = '15s'")
    helpers._run(helpers._swap(helpers._definition(function), old, new, function))


def upgrade() -> None:
    _edit(MANAGERS, EVERYBODY)


def downgrade() -> None:
    _edit(EVERYBODY, MANAGERS)
