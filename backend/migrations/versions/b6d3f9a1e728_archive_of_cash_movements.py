"""A manager reads every cash movement of the branch in one list

finex_api_cash_archive() lists the movements of all cashboxes of the branch and of its
vault, also of employees who left, with the totals of each currency for the same filter.
What a movement was for comes from finex_api_list_vouchers(), so that both lists agree.

Revision ID: b6d3f9a1e728
Revises: a7e2b9d5c413
Create Date: 2027-01-02
"""
from typing import Sequence, Union

from alembic import op


revision: str = "b6d3f9a1e728"
down_revision: Union[str, Sequence[str], None] = "a7e2b9d5c413"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


SIGNATURE = """public.finex_api_cash_archive(
    integer, integer, boolean, text, text, timestamptz, timestamptz, integer, integer)"""

ARCHIVE = """
    CREATE FUNCTION public.finex_api_cash_archive(
        p_actor_id integer, p_user_id integer, p_vault boolean, p_currency_code text,
        p_type text, p_from timestamptz, p_to timestamptz, p_skip integer, p_limit integer)
    RETURNS TABLE(owners json, totals json, movement_count bigint, movements json)
    LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
    AS $function$
    DECLARE
        v_branch integer;
    BEGIN
        PERFORM finex_private.require_actor(p_actor_id, NULL);
        SELECT u.branch_id INTO v_branch FROM public.users u
        WHERE u.user_id = p_actor_id AND u.role = 'manager';
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Only a manager reads the cash archive' USING ERRCODE = '42501';
        END IF;
        RETURN QUERY
        WITH moves AS MATERIALIZED (
            SELECT t.cashbox_transaction_id AS id, t.transaction_type = 'deposit' AS is_deposit,
                   t.amount, t.balance_after, t.created_at, t.user_id AS actor_id,
                   b.user_id AS owner_id, b.currency_id
            FROM public.cashbox_transactions t
            JOIN public.cashboxes b ON b.cashbox_id = t.cashbox_id
            JOIN public.currencies c ON c.currency_id = b.currency_id
            WHERE b.branch_id = v_branch
              AND (p_user_id IS NULL OR b.user_id = p_user_id)
              AND (NOT p_vault OR b.user_id IS NULL)
              AND (p_currency_code IS NULL OR c.currency_code = p_currency_code)
              AND (p_type IS NULL OR t.transaction_type = p_type)
              AND (p_from IS NULL OR t.created_at >= p_from)
              AND (p_to IS NULL OR t.created_at < p_to)
        ), page AS MATERIALIZED (
            SELECT m.* FROM moves m ORDER BY m.id DESC OFFSET p_skip LIMIT p_limit
        )
        SELECT (SELECT coalesce(json_agg(json_build_object(
                           'user_id', u.user_id, 'full_name', u.full_name)
                       ORDER BY u.full_name, u.user_id), '[]'::json)
                FROM public.users u
                WHERE EXISTS (SELECT 1 FROM public.cashboxes b
                              WHERE b.user_id = u.user_id AND b.branch_id = v_branch)),
               (SELECT coalesce(json_agg(json_build_object(
                           'currency_code', c.currency_code,
                           'total_in', s.total_in::text, 'total_out', s.total_out::text)
                       ORDER BY c.exchange_priority), '[]'::json)
                FROM (SELECT m.currency_id,
                             coalesce(sum(m.amount) FILTER (WHERE m.is_deposit), 0.00)
                                 AS total_in,
                             coalesce(sum(m.amount) FILTER (WHERE NOT m.is_deposit), 0.00)
                                 AS total_out
                      FROM moves m GROUP BY m.currency_id) s
                JOIN public.currencies c ON c.currency_id = s.currency_id),
               (SELECT count(*) FROM moves),
               (SELECT coalesce(json_agg(json_build_object(
                           'movement_id', p.id, 'is_deposit', p.is_deposit,
                           'amount', p.amount::text, 'currency_code', c.currency_code,
                           'balance_after', p.balance_after::text,
                           'cashbox_owner', owner.full_name, 'performed_by', actor.full_name,
                           'created_at', p.created_at, 'entry_id', l.journal_entry_id,
                           'kind', v.kind, 'category_name', v.category_name,
                           'description', v.description,
                           'transfer_reference', v.transfer_reference,
                           'void_reason', v.void_reason, 'voids_entry_id', v.voids_entry_id)
                       ORDER BY p.id DESC), '[]'::json)
                FROM page p
                JOIN public.currencies c ON c.currency_id = p.currency_id
                JOIN public.users actor ON actor.user_id = p.actor_id
                LEFT JOIN public.users owner ON owner.user_id = p.owner_id
                LEFT JOIN public.cashbox_journal_links l ON l.cashbox_transaction_id = p.id
                LEFT JOIN LATERAL public.finex_api_list_vouchers(
                    p_actor_id, NULL, NULL, NULL, l.journal_entry_id, 0, 1) v
                  ON l.journal_entry_id IS NOT NULL);
    END;
    $function$
"""


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    op.execute(ARCHIVE)
    op.execute(f"REVOKE ALL ON FUNCTION {SIGNATURE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {SIGNATURE} TO finex_app")


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    op.execute(f"DROP FUNCTION {SIGNATURE}")
