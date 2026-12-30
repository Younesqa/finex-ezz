"""Cashboxes and valuation rates are read only by the verified actor

Five functions took the reader from a parameter. Whoever has the password of the API
account could name any user and read the cashboxes, statements and rates of every branch.
Now each demands, as its first statement, the proof of app/core/db_actor.py:
- finex_api_list_cashboxes(), finex_api_cashbox_statement(),
  finex_api_list_valuation_rates(), finex_api_branch_currencies(): p_actor_id must be the
  verified actor;
- finex_api_branch_has_cash(): it names a branch, so the verified actor must be a manager or
  hold can_manage_branches, like whoever may deactivate a branch.
What each of them returns, and to whom within the branch, is unchanged. No row and no
privilege is changed, and nothing that writes.

The API of this version needs nothing new from an older schema, but an older API cannot
read cashboxes with this one.

Revision ID: e5b1c8d3f260
Revises: c3d9e5a7f148
Create Date: 2026-12-24
"""
from typing import Sequence, Union

from alembic import op
from sqlalchemy import text


revision: str = "e5b1c8d3f260"
down_revision: Union[str, Sequence[str], None] = "c3d9e5a7f148"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


READERS = (
    "public.finex_api_list_cashboxes(integer, boolean)",
    "public.finex_api_cashbox_statement(integer, integer, text, timestamp with time zone,"
    " timestamp with time zone, integer, integer)",
    "public.finex_api_list_valuation_rates(integer)",
    "public.finex_api_branch_currencies(integer)",
)
BEGIN = "\n        BEGIN\n"
PROVEN = BEGIN + " " * 12 + "PERFORM finex_private.require_actor(p_actor_id, NULL);\n"

HAS_CASH = """
    CREATE OR REPLACE FUNCTION public.finex_api_branch_has_cash(p_branch_id integer)
    RETURNS boolean
    LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
    AS $function$
        BEGIN
            PERFORM finex_private.require_actor(
                public.finex_verified_actor(), 'can_manage_branches');
            RETURN EXISTS (SELECT 1 FROM public.cashboxes
                           WHERE branch_id = p_branch_id AND balance <> 0);
        END;
        $function$
"""
PREVIOUS_HAS_CASH = """
    CREATE OR REPLACE FUNCTION public.finex_api_branch_has_cash(p_branch_id integer)
    RETURNS boolean
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
    AS $function$
            SELECT EXISTS (SELECT 1 FROM public.cashboxes
                           WHERE branch_id = p_branch_id AND balance <> 0)
        $function$
"""


def _patch(signature: str, old: str, new: str) -> None:
    """Replace one passage. The rest, the owner and the privileges stay as they are."""
    connection = op.get_bind()
    source = connection.scalar(
        text("SELECT pg_get_functiondef(CAST(:f AS regprocedure))"), {"f": signature}
    ).replace("\r\n", "\n")
    if source.count(old) != 1 or (new == PROVEN and "require_actor" in source):
        raise RuntimeError(f"{signature} is not the version that this migration expects")
    connection.exec_driver_sql(source.replace(old, new).replace("%", "%%"))


def upgrade() -> None:
    for signature in READERS:
        _patch(signature, BEGIN, PROVEN)
    op.execute(HAS_CASH)


def downgrade() -> None:
    for signature in READERS:
        _patch(signature, PROVEN, BEGIN)
    op.execute(PREVIOUS_HAS_CASH)
