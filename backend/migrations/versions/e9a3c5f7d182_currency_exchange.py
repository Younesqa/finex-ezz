"""Employees buy and sell currency at the rates of the managers

- finex_api_create_exchange() trades a pair of exchange_rates from the actor's own two
  cashboxes. The rate may differ from the manager's by exchange_rates.margin_percent at
  most (0 until a manager sets it). It posts the exchange with post_exchange_transaction()
  or, from exchange_approval_threshold_usd on, leaves it pending for an employee: nothing
  moves until a manager of the branch approves. Such an exchange, one of category cash and
  one from customer_identification_threshold_usd on name a customer.
- finex_api_decide_exchange() approves or rejects a pending exchange as a manager of its
  branch, or cancels it as the employee who asked. Approval pays from that employee's
  cashboxes, at the agreed rate.

The actor is finex_verified_actor(), never a parameter. exchange_rate_history also keeps
changes of the margin. No existing row changes.

Lock order: users by id, the exchange rate, the transaction, the cashboxes by id.

Downgrade is refused while exchanges are pending. It drops the margins and their history;
posted exchanges stay.

Revision ID: e9a3c5f7d182
Revises: d7e4b2a9c651
Create Date: 2026-12-22
"""
from typing import Sequence, Union

from alembic import op


revision: str = "e9a3c5f7d182"
down_revision: Union[str, Sequence[str], None] = "d7e4b2a9c651"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


THRESHOLD = "exchange_approval_threshold_usd"
# public is on their path because validate_transaction_customer() relies on it.
FUNCTIONS = (
    "finex_api_create_exchange(text, text, integer, integer, numeric, numeric, numeric,"
    " integer, text)",
    "finex_api_decide_exchange(integer, text, text)",
)

# The caller holds the employee's row, so the cashboxes keep their owner and branch.
POST = """
    CREATE FUNCTION finex_private.check_exchange_cash(t public.transactions)
    RETURNS void
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp
    AS $function$
    DECLARE
        v_boxes integer;
        v_paying numeric;
    BEGIN
        SELECT count(*), max(b.balance) FILTER (WHERE b.currency_id = t.from_currency_id)
        INTO v_boxes, v_paying
        FROM (SELECT currency_id, balance FROM public.cashboxes
              WHERE user_id = t.user_id AND branch_id = t.branch_id AND is_active
                AND currency_id IN (t.from_currency_id, t.to_currency_id)
              ORDER BY cashbox_id FOR UPDATE) b;
        IF v_boxes <> 2 THEN
            RAISE EXCEPTION 'no_cashbox' USING ERRCODE = 'FX409';
        END IF;
        IF v_paying < t.amount THEN
            RAISE EXCEPTION 'insufficient_balance' USING ERRCODE = 'FX409';
        END IF;
        IF NOT public.has_accounting_valuation(t.from_currency_id, t.branch_id)
           OR NOT public.has_accounting_valuation(t.to_currency_id, t.branch_id) THEN
            RAISE EXCEPTION 'no_valuation' USING ERRCODE = 'FX409';
        END IF;
    END;
    $function$
"""

CREATE = """
    CREATE FUNCTION public.finex_api_create_exchange(
        p_operation text, p_category text, p_base_currency_id integer,
        p_quote_currency_id integer, p_base_amount numeric, p_quote_amount numeric,
        p_rate numeric, p_customer_id integer, p_notes text
    ) RETURNS integer
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
    AS $function$
    DECLARE
        v_actor public.users;
        v_rate public.exchange_rates;
        v_official numeric;
        v_buy boolean := p_operation = 'buy';
        v_approval_from numeric;
        v_customer_from numeric;
        v_paid_rate numeric;
        v_paid_usd numeric;
        v_value numeric;
        t public.transactions;
    BEGIN
        SELECT * INTO v_actor FROM public.users
        WHERE user_id = public.finex_verified_actor() FOR SHARE;
        IF NOT FOUND OR NOT v_actor.is_active OR v_actor.must_change_password
           OR v_actor.role NOT IN ('manager', 'employee') THEN
            RAISE EXCEPTION 'Not authorized to trade currency' USING ERRCODE = '42501';
        END IF;

        -- The upper bounds also refuse NaN and infinity.
        IF (p_operation IN ('buy', 'sell') AND p_category IN ('quick', 'cash')
            AND p_base_amount > 0 AND p_base_amount < 1e15
            AND p_base_amount = round(p_base_amount, 2)
            AND p_quote_amount > 0 AND p_quote_amount < 1e15
            AND p_quote_amount = round(p_quote_amount, 2)
            AND p_rate > 0 AND p_rate < 1e9 AND p_rate = round(p_rate, 8)) IS NOT TRUE THEN
            RAISE EXCEPTION 'invalid_exchange' USING ERRCODE = 'FX409';
        END IF;

        SELECT r.* INTO v_rate
        FROM public.exchange_rates r
        JOIN public.currencies b ON b.currency_id = r.base_currency_id AND b.is_active
        JOIN public.currencies q ON q.currency_id = r.quote_currency_id AND q.is_active
        WHERE r.base_currency_id = p_base_currency_id
          AND r.quote_currency_id = p_quote_currency_id
        FOR SHARE OF r;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'no_rate' USING ERRCODE = 'FX409';
        END IF;
        v_official := CASE WHEN v_buy THEN v_rate.buy_rate ELSE v_rate.sell_rate END;
        IF abs(p_rate - v_official) > v_official * v_rate.margin_percent / 100 THEN
            RAISE EXCEPTION 'rate_outside_margin' USING ERRCODE = 'FX409';
        END IF;
        -- Either amount may be the one that was agreed; the other follows from the rate.
        IF p_quote_amount <> round(p_base_amount * p_rate, 2)
           AND p_base_amount <> round(p_quote_amount / p_rate, 2) THEN
            RAISE EXCEPTION 'amounts_mismatch' USING ERRCODE = 'FX409';
        END IF;

        -- "from" leaves the company, "to" enters it.
        t.branch_id := v_actor.branch_id;
        t.user_id := v_actor.user_id;
        t.from_currency_id := CASE WHEN v_buy THEN p_quote_currency_id
                                   ELSE p_base_currency_id END;
        t.to_currency_id := CASE WHEN v_buy THEN p_base_currency_id
                                 ELSE p_quote_currency_id END;
        t.amount := CASE WHEN v_buy THEN p_quote_amount ELSE p_base_amount END;
        t.converted_amount := CASE WHEN v_buy THEN p_base_amount ELSE p_quote_amount END;
        PERFORM finex_private.check_exchange_cash(t);

        v_paid_rate := public.get_accounting_usd_rate(
            t.from_currency_id, t.branch_id, CURRENT_TIMESTAMP);
        v_paid_usd := round(t.amount * v_paid_rate, 4);
        v_value := greatest(v_paid_usd, round(t.converted_amount
            * public.get_accounting_usd_rate(
                t.to_currency_id, t.branch_id, CURRENT_TIMESTAMP), 4));
        IF v_paid_usd <= 0 THEN
            RAISE EXCEPTION 'invalid_exchange' USING ERRCODE = 'FX409';
        END IF;
        SELECT max(setting_value::numeric) FILTER (
                   WHERE setting_key = 'exchange_approval_threshold_usd'),
               max(setting_value::numeric) FILTER (
                   WHERE setting_key = 'customer_identification_threshold_usd')
        INTO v_approval_from, v_customer_from FROM public.system_settings
        WHERE setting_key IN ('exchange_approval_threshold_usd',
                              'customer_identification_threshold_usd');
        IF (v_approval_from > 0 AND v_customer_from > 0) IS NOT TRUE THEN
            RAISE EXCEPTION 'not_configured' USING ERRCODE = 'FX409';
        END IF;

        IF p_customer_id IS NULL THEN
            IF p_category = 'cash' OR v_value >= least(v_approval_from, v_customer_from) THEN
                RAISE EXCEPTION 'customer_required' USING ERRCODE = 'FX409';
            END IF;
        ELSE
            PERFORM 1 FROM public.customers
            WHERE customer_id = p_customer_id AND is_active
              AND (v_actor.role = 'manager' OR branch_id = v_actor.branch_id)
            FOR SHARE;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'customer_not_found' USING ERRCODE = 'FX409';
            END IF;
        END IF;

        INSERT INTO public.transactions (
            branch_id, user_id, customer_id, transaction_type, transaction_category,
            from_currency_id, to_currency_id, amount, exchange_rate, converted_amount,
            amount_usd, usd_conversion_rate, transaction_status, notes)
        VALUES (
            t.branch_id, t.user_id, p_customer_id, 'exchange', p_category,
            t.from_currency_id, t.to_currency_id, t.amount, p_rate, t.converted_amount,
            v_paid_usd, v_paid_rate,
            CASE WHEN v_value >= v_approval_from AND v_actor.role <> 'manager'
                 THEN 'pending' ELSE 'approved' END,
            nullif(btrim(p_notes), ''))
        RETURNING * INTO t;
        INSERT INTO public.transaction_items
            (transaction_id, item_type, currency_id, amount, exchange_rate)
        VALUES (t.transaction_id, 'out', t.from_currency_id, t.amount, p_rate),
               (t.transaction_id, 'in', t.to_currency_id, t.converted_amount, p_rate);

        IF t.transaction_status = 'pending' THEN
            INSERT INTO public.approvals (transaction_id, requested_by, request_reason)
            VALUES (t.transaction_id, t.user_id, t.notes);
        ELSE
            PERFORM public.post_exchange_transaction(t.transaction_id);
            UPDATE public.transactions SET transaction_status = 'completed'
            WHERE transaction_id = t.transaction_id;
        END IF;
        RETURN t.transaction_id;
    END;
    $function$
"""

DECIDE = """
    CREATE FUNCTION public.finex_api_decide_exchange(
        p_transaction_id integer, p_decision text, p_notes text
    ) RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
    AS $function$
    DECLARE
        v_actor_id integer := public.finex_verified_actor();
        v_actor public.users;
        v_employee public.users;
        t public.transactions;
    BEGIN
        -- The employee and the branch of a transaction never change.
        SELECT * INTO t FROM public.transactions
        WHERE transaction_id = p_transaction_id AND transaction_type = 'exchange';
        PERFORM 1 FROM public.users WHERE user_id IN (v_actor_id, t.user_id)
        ORDER BY user_id FOR SHARE;
        SELECT * INTO v_actor FROM public.users WHERE user_id = v_actor_id;
        IF NOT FOUND OR NOT v_actor.is_active OR v_actor.must_change_password THEN
            RAISE EXCEPTION 'Not authorized to decide exchanges' USING ERRCODE = '42501';
        END IF;
        IF t.transaction_id IS NULL
           OR NOT (t.user_id = v_actor_id
                   OR v_actor.role = 'manager' AND v_actor.branch_id = t.branch_id) THEN
            RAISE EXCEPTION 'exchange_not_found' USING ERRCODE = 'FX404';
        END IF;
        IF (CASE p_decision
                WHEN 'cancel' THEN t.user_id = v_actor_id
                WHEN 'approve' THEN v_actor.role = 'manager'
                                    AND v_actor.branch_id = t.branch_id
                WHEN 'reject' THEN v_actor.role = 'manager'
                                   AND v_actor.branch_id = t.branch_id
            END) IS NOT TRUE THEN
            RAISE EXCEPTION 'Not authorized for this decision' USING ERRCODE = '42501';
        END IF;

        SELECT * INTO t FROM public.transactions
        WHERE transaction_id = p_transaction_id FOR UPDATE;
        IF t.transaction_status <> 'pending' THEN
            RAISE EXCEPTION 'already_decided' USING ERRCODE = 'FX409';
        END IF;
        UPDATE public.approvals
        SET approval_status = CASE WHEN p_decision = 'approve' THEN 'approved'
                                   ELSE 'rejected' END,
            reviewed_by = v_actor_id, reviewed_at = clock_timestamp(),
            review_notes = nullif(btrim(p_notes), '')
        WHERE transaction_id = p_transaction_id AND approval_status = 'pending';

        IF p_decision <> 'approve' THEN
            UPDATE public.transactions
            SET transaction_status = CASE p_decision WHEN 'cancel' THEN 'cancelled'
                                                     ELSE 'rejected' END
            WHERE transaction_id = p_transaction_id;
            RETURN;
        END IF;
        SELECT * INTO v_employee FROM public.users WHERE user_id = t.user_id;
        IF NOT v_employee.is_active OR v_employee.branch_id <> t.branch_id THEN
            RAISE EXCEPTION 'employee_unavailable' USING ERRCODE = 'FX409';
        END IF;
        PERFORM finex_private.check_exchange_cash(t);
        UPDATE public.transactions SET transaction_status = 'approved'
        WHERE transaction_id = p_transaction_id;
        PERFORM public.post_exchange_transaction(p_transaction_id);
        UPDATE public.transactions SET transaction_status = 'completed'
        WHERE transaction_id = p_transaction_id;
    END;
    $function$
"""


def _archive(margin: bool) -> str:
    """archive_exchange_rate(), with or without the margin."""
    def when(sql):
        return sql if margin else ""

    columns = f"""rate_id, base_currency_id, quote_currency_id, old_buy_rate, old_sell_rate,
                new_buy_rate, new_sell_rate, changed_by, changed_at, change_type
                {when(", old_margin_percent, new_margin_percent")}"""
    return f"""
    CREATE OR REPLACE FUNCTION public.archive_exchange_rate() RETURNS trigger
    LANGUAGE plpgsql
    AS $function$
    BEGIN
        IF TG_OP = 'INSERT' THEN
            INSERT INTO public.exchange_rate_history ({columns})
            VALUES (NEW.rate_id, NEW.base_currency_id, NEW.quote_currency_id, NULL, NULL,
                    NEW.buy_rate, NEW.sell_rate, NEW.updated_by,
                    COALESCE(NEW.updated_at, CURRENT_TIMESTAMP), 'INSERT'
                    {when(", NULL, NEW.margin_percent")});
        ELSIF ROW(OLD.base_currency_id, OLD.quote_currency_id, OLD.buy_rate, OLD.sell_rate
                  {when(", OLD.margin_percent")})
              IS DISTINCT FROM
              ROW(NEW.base_currency_id, NEW.quote_currency_id, NEW.buy_rate, NEW.sell_rate
                  {when(", NEW.margin_percent")}) THEN
            INSERT INTO public.exchange_rate_history ({columns})
            VALUES (NEW.rate_id, NEW.base_currency_id, NEW.quote_currency_id,
                    OLD.buy_rate, OLD.sell_rate, NEW.buy_rate, NEW.sell_rate,
                    NEW.updated_by, CURRENT_TIMESTAMP, 'UPDATE'
                    {when(", OLD.margin_percent, NEW.margin_percent")});
        END IF;
        RETURN NEW;
    END;
    $function$
    """


def upgrade() -> None:
    op.execute("""
        ALTER TABLE public.exchange_rates
            ADD COLUMN margin_percent numeric(4,2) NOT NULL DEFAULT 0
            CONSTRAINT chk_exchange_margin CHECK (margin_percent BETWEEN 0 AND 5)
    """)
    op.execute("""
        ALTER TABLE public.exchange_rate_history
            ADD COLUMN old_margin_percent numeric(4,2),
            ADD COLUMN new_margin_percent numeric(4,2)
    """)
    op.execute(_archive(margin=True))
    op.execute(f"""
        INSERT INTO public.system_settings (setting_key, setting_value, description)
        VALUES ('{THRESHOLD}', '5000',
                'An employee''s exchange from this value in USD on needs a manager')
        ON CONFLICT (setting_key) DO NOTHING
    """)
    for statement in (POST, CREATE, DECIDE):
        op.execute(statement)
    op.execute("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA finex_private FROM PUBLIC")
    for signature in FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION public.{signature} FROM PUBLIC")
        op.execute(f"""
            DO $$ BEGIN
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finex_app') THEN
                    GRANT EXECUTE ON FUNCTION public.{signature} TO finex_app;
                END IF;
            END $$
        """)


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM public.transactions
                       WHERE transaction_type = 'exchange'
                         AND transaction_status = 'pending') THEN
                RAISE EXCEPTION 'Decide the pending exchanges before the downgrade';
            END IF;
        END $$
    """)
    for signature in FUNCTIONS:
        op.execute(f"DROP FUNCTION public.{signature}")
    op.execute("DROP FUNCTION finex_private.check_exchange_cash(public.transactions)")
    op.execute(f"DELETE FROM public.system_settings WHERE setting_key = '{THRESHOLD}'")
    op.execute(_archive(margin=False))
    op.execute("""
        ALTER TABLE public.exchange_rate_history
            DROP COLUMN old_margin_percent, DROP COLUMN new_margin_percent
    """)
    op.execute("ALTER TABLE public.exchange_rates DROP COLUMN margin_percent")
