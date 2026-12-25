"""The balance sheet and the income statement of a branch can be read

finex_api_branch_accounts() returns the balance of every account from the posted journal
entries of one branch: that of the verified actor, who must be a manager or hold
can_view_financial_reports. No parameter names a branch, so nobody can ask for another one.
The amounts are the USD values that each entry was posted with.

It only reads. No row, table, view or other function is changed. The API account still
cannot read the journal itself, nor the views of the whole company.

The API of this version works without it: only the two statements answer 503.

Revision ID: a7c4e1f9b268
Revises: e5b1c8d3f260
Create Date: 2026-12-24
"""
from typing import Sequence, Union

from alembic import op


revision: str = "a7c4e1f9b268"
down_revision: Union[str, Sequence[str], None] = "e5b1c8d3f260"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


SIGNATURE = (
    "public.finex_api_branch_accounts(integer, timestamp with time zone,"
    " timestamp with time zone)"
)


def upgrade() -> None:
    # Assets and expenses grow on the debit side, the other types on the credit side.
    # The headings of the chart of accounts are left out unless something was posted there.
    op.execute("""
        CREATE FUNCTION public.finex_api_branch_accounts(
            p_actor_id integer, p_from timestamptz, p_to timestamptz)
        RETURNS TABLE(branch_name text, account_code text, account_name text,
                      account_type text, amount_usd numeric)
        LANGUAGE plpgsql STABLE SECURITY DEFINER
        SET search_path = pg_catalog, public, pg_temp
        AS $function$
        #variable_conflict use_column
        BEGIN
            PERFORM finex_private.require_actor(p_actor_id, 'can_view_financial_reports');
            RETURN QUERY
            WITH sums AS (
                SELECT l.account_id,
                       sum(coalesce(l.debit_usd, 0) - coalesce(l.credit_usd, 0)) AS net_debit
                FROM public.journal_entries j
                JOIN public.journal_entry_lines l ON l.entry_id = j.entry_id
                WHERE j.branch_id = (SELECT u.branch_id FROM public.users u
                                     WHERE u.user_id = p_actor_id)
                  AND j.entry_status = 'posted'
                  AND (p_from IS NULL OR j.entry_date >= p_from)
                  AND (p_to IS NULL OR j.entry_date < p_to)
                GROUP BY l.account_id
            )
            SELECT b.branch_name::text, a.account_code::text, a.account_name::text,
                   a.account_type::text,
                   coalesce(CASE WHEN a.account_type IN ('asset', 'expense')
                                 THEN s.net_debit ELSE -s.net_debit END, 0)::numeric(20, 4)
            FROM public.users u
            JOIN public.branches b ON b.branch_id = u.branch_id
            CROSS JOIN public.accounts a
            LEFT JOIN sums s ON s.account_id = a.account_id
            WHERE u.user_id = p_actor_id
              AND (s.account_id IS NOT NULL
                   OR a.is_active AND NOT EXISTS (
                       SELECT 1 FROM public.accounts c
                       WHERE c.parent_account_id = a.account_id))
            ORDER BY a.account_code;
        END;
        $function$
    """)
    op.execute(f"REVOKE ALL ON FUNCTION {SIGNATURE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {SIGNATURE} TO finex_app")


def downgrade() -> None:
    op.execute(f"DROP FUNCTION {SIGNATURE}")
