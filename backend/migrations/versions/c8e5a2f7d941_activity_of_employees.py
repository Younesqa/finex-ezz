"""A manager reads what each employee of the branch did in a period

finex_api_employee_activity() sums, for each employee and currency: the transfers they issued
and paid out, the exchanges, the cash in and out of their cashbox, and the differences of
their closings. Only what happened in the branch of the manager counts, so an employee who
moved away is still listed with what they did here.

Revision ID: c8e5a2f7d941
Revises: b6d3f9a1e728
Create Date: 2027-01-02
"""
from typing import Sequence, Union

from alembic import op


revision: str = "c8e5a2f7d941"
down_revision: Union[str, Sequence[str], None] = "b6d3f9a1e728"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


SIGNATURE = "public.finex_api_employee_activity(integer, timestamptz, timestamptz)"

ACTIVITY = """
    CREATE FUNCTION public.finex_api_employee_activity(
        p_actor_id integer, p_from timestamptz, p_to timestamptz)
    RETURNS TABLE(user_id integer, full_name text, is_active boolean, closings bigint,
                  currencies json)
    LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
    AS $function$
    #variable_conflict use_column
    DECLARE
        v_branch integer;
    BEGIN
        PERFORM finex_private.require_actor(p_actor_id, NULL);
        SELECT u.branch_id INTO v_branch FROM public.users u
        WHERE u.user_id = p_actor_id AND u.role = 'manager';
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Only a manager reads the activity of employees'
                USING ERRCODE = '42501';
        END IF;
        RETURN QUERY
        WITH events AS (
            -- As the home screen counts them.
            SELECT t.user_id, t.from_currency_id AS currency_id, 'issued' AS kind, t.amount,
                   d.fee_amount AS fee
            FROM public.transactions t
            JOIN public.transfer_details d ON d.transaction_id = t.transaction_id
            WHERE t.branch_id = v_branch AND t.transaction_type = 'outgoing_transfer'
              AND t.transaction_status NOT IN ('rejected', 'cancelled')
              AND t.created_at >= p_from AND t.created_at < p_to
            UNION ALL
            SELECT d.payout_user_id, t.from_currency_id, 'paid', t.amount, 0
            FROM public.transfer_details d
            JOIN public.transactions t ON t.transaction_id = d.transaction_id
            WHERE d.payout_branch_id = v_branch AND d.payout_status = 'paid'
              AND d.paid_at >= p_from AND d.paid_at < p_to
            UNION ALL
            -- In the base currency of the pair, as the list of exchanges shows them.
            SELECT t.user_id, CASE WHEN x.buy THEN t.to_currency_id
                                   ELSE t.from_currency_id END,
                   CASE WHEN x.buy THEN 'bought' ELSE 'sold' END,
                   CASE WHEN x.buy THEN t.converted_amount ELSE t.amount END, 0
            FROM public.transactions t
            JOIN public.currencies paid ON paid.currency_id = t.from_currency_id
            JOIN public.currencies received ON received.currency_id = t.to_currency_id
            CROSS JOIN LATERAL (
                SELECT received.exchange_priority < paid.exchange_priority AS buy) x
            WHERE t.branch_id = v_branch AND t.transaction_type = 'exchange'
              AND t.transaction_status = 'completed'
              AND t.created_at >= p_from AND t.created_at < p_to
            UNION ALL
            SELECT b.user_id, b.currency_id,
                   CASE m.transaction_type WHEN 'deposit' THEN 'cash_in' ELSE 'cash_out' END,
                   m.amount, 0
            FROM public.cashbox_transactions m
            JOIN public.cashboxes b ON b.cashbox_id = m.cashbox_id
            WHERE b.branch_id = v_branch AND b.user_id IS NOT NULL
              AND m.created_at >= p_from AND m.created_at < p_to
            UNION ALL
            SELECT c.user_id, l.currency_id,
                   CASE WHEN l.counted < l.expected THEN 'shortage' ELSE 'surplus' END,
                   abs(l.counted - l.expected), 0
            FROM public.cashbox_closings c
            JOIN public.cashbox_closing_lines l ON l.closing_id = c.closing_id
            WHERE c.branch_id = v_branch AND c.status = 'closed' AND l.counted <> l.expected
              AND c.created_at >= p_from AND c.created_at < p_to
        ), sums AS (
            SELECT e.user_id, e.currency_id,
                   count(*) FILTER (WHERE e.kind = 'issued') AS issued_count,
                   sum(e.amount) FILTER (WHERE e.kind = 'issued') AS issued,
                   sum(e.fee) FILTER (WHERE e.kind = 'issued') AS fees,
                   count(*) FILTER (WHERE e.kind = 'paid') AS paid_count,
                   sum(e.amount) FILTER (WHERE e.kind = 'paid') AS paid,
                   count(*) FILTER (WHERE e.kind = 'bought') AS bought_count,
                   sum(e.amount) FILTER (WHERE e.kind = 'bought') AS bought,
                   count(*) FILTER (WHERE e.kind = 'sold') AS sold_count,
                   sum(e.amount) FILTER (WHERE e.kind = 'sold') AS sold,
                   sum(e.amount) FILTER (WHERE e.kind = 'cash_in') AS cash_in,
                   sum(e.amount) FILTER (WHERE e.kind = 'cash_out') AS cash_out,
                   sum(e.amount) FILTER (WHERE e.kind = 'shortage') AS shortage,
                   sum(e.amount) FILTER (WHERE e.kind = 'surplus') AS surplus
            FROM events e GROUP BY e.user_id, e.currency_id
        ), closed AS (
            SELECT c.user_id, count(*) AS closings FROM public.cashbox_closings c
            WHERE c.branch_id = v_branch AND c.status = 'closed'
              AND c.created_at >= p_from AND c.created_at < p_to
            GROUP BY c.user_id
        )
        SELECT u.user_id, u.full_name::text, u.is_active, coalesce(k.closings, 0),
               coalesce((
                   SELECT json_agg(json_build_object(
                       'currency_code', c.currency_code,
                       'issued_count', s.issued_count, 'issued', coalesce(s.issued, 0)::text,
                       'fees', coalesce(s.fees, 0)::text,
                       'paid_count', s.paid_count, 'paid', coalesce(s.paid, 0)::text,
                       'bought_count', s.bought_count, 'bought', coalesce(s.bought, 0)::text,
                       'sold_count', s.sold_count, 'sold', coalesce(s.sold, 0)::text,
                       'cash_in', coalesce(s.cash_in, 0)::text,
                       'cash_out', coalesce(s.cash_out, 0)::text,
                       'shortage', coalesce(s.shortage, 0)::text,
                       'surplus', coalesce(s.surplus, 0)::text)
                       ORDER BY c.exchange_priority, c.currency_id)
                   FROM sums s JOIN public.currencies c ON c.currency_id = s.currency_id
                   WHERE s.user_id = u.user_id), '[]'::json)
        FROM public.users u LEFT JOIN closed k ON k.user_id = u.user_id
        WHERE u.branch_id = v_branch OR k.user_id IS NOT NULL
           OR EXISTS (SELECT 1 FROM sums s WHERE s.user_id = u.user_id)
        ORDER BY u.full_name, u.user_id;
    END;
    $function$
"""


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    op.execute(ACTIVITY)
    op.execute(f"REVOKE ALL ON FUNCTION {SIGNATURE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {SIGNATURE} TO finex_app")


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    op.execute(f"DROP FUNCTION {SIGNATURE}")
