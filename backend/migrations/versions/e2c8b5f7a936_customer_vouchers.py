"""Customers deposit, withdraw, borrow and repay through vouchers

finex_api_post_customer_voucher() takes the verified actor and in one step moves the cash of
the actor's own cashbox, posts a balanced entry, and changes the balance of a customer of
the own branch:
    customer_deposit       cash in,  2200 - Customer Balances Payable; not while in debt
    customer_withdrawal    cash out, 2200; no more than the customer has
    receivable_settlement  cash in,  1300 - Customer Receivables; no more than the debt
    credit_advance         cash out, 1300; only by a manager, and not while there is credit
So a balance is above zero (2200) or below zero (1300) and never changes sign in one voucher.
A mistake is corrected with the opposite voucher. A key is posted once.

These are the rules of finex_post_customer_voucher_internal(), which refuses every database
but one named finex_db, knows no verified actor and is granted to nobody. It stays as it is.

finex_api_customer_account() reads the balances and the vouchers of a customer of the own
branch. The list of vouchers now names the customer and the purpose.

Downgrade refuses while there are customer vouchers.

Revision ID: e2c8b5f7a936
Revises: c7a5d2e8f413
Create Date: 2026-12-25
"""
import importlib.util
from pathlib import Path
from typing import Sequence, Union

from alembic import op


revision: str = "e2c8b5f7a936"
down_revision: Union[str, Sequence[str], None] = "c7a5d2e8f413"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


POST = """
    CREATE FUNCTION public.finex_api_post_customer_voucher(
        p_actor_id integer, p_customer_id integer, p_purpose text, p_currency_id integer,
        p_amount numeric, p_idempotency_key uuid, p_description text,
        OUT o_entry_id bigint, OUT o_already_processed boolean)
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
    AS $function$
    DECLARE
        v_actor record;
        v_box record;
        v_receipt boolean := p_purpose IN ('customer_deposit', 'receivable_settlement');
        v_balance numeric(20, 2);
        v_new_balance numeric(20, 2);
        v_cash bigint;
        v_customer_account bigint;
        v_rate numeric;
        v_usd numeric(20, 4);
        v_voucher bigint;
        v_movement integer;
        v_same boolean;
    BEGIN
        -- Every employee serves the customers of the own branch (EMPLOYEE_PERMISSIONS).
        PERFORM finex_private.require_actor(p_actor_id, NULL);
        IF p_idempotency_key IS NULL THEN
            RAISE EXCEPTION 'مفتاح العملية مطلوب.' USING ERRCODE = 'FX400';
        END IF;
        IF p_purpose IS NULL OR p_purpose NOT IN ('customer_deposit', 'customer_withdrawal',
                                                  'receivable_settlement', 'credit_advance') THEN
            RAISE EXCEPTION 'غرض السند غير معروف.' USING ERRCODE = 'FX400';
        END IF;
        -- NaN and Infinity are greater than any amount.
        IF p_amount IS NULL OR p_amount <= 0 OR p_amount >= 1e14
           OR p_amount <> round(p_amount, 2) THEN
            RAISE EXCEPTION 'المبلغ غير صالح.' USING ERRCODE = 'FX400';
        END IF;
        IF length(p_description) > 500 THEN
            RAISE EXCEPTION 'البيان أطول من 500 حرف.' USING ERRCODE = 'FX400';
        END IF;

        PERFORM pg_advisory_xact_lock(hashtextextended(p_idempotency_key::text, 0));
        IF EXISTS (SELECT 1 FROM public.cashbox_transactions
                   WHERE idempotency_key = p_idempotency_key) THEN
            SELECT v.journal_entry_id,
                   v.created_by = p_actor_id AND v.customer_id = p_customer_id
                   AND v.voucher_purpose = p_purpose AND v.currency_id = p_currency_id
                   AND v.amount = p_amount AND v.description IS NOT DISTINCT FROM p_description
            INTO o_entry_id, v_same
            FROM public.customer_vouchers v WHERE v.idempotency_key = p_idempotency_key;
            IF v_same IS NOT TRUE THEN
                RAISE EXCEPTION 'استُخدم مفتاح العملية من قبل لعملية مختلفة.'
                    USING ERRCODE = 'FX412';
            END IF;
            o_already_processed := true;
            RETURN;
        END IF;

        SELECT u.branch_id, u.role = 'manager' AS is_manager INTO v_actor
        FROM public.users u WHERE u.user_id = p_actor_id;
        IF p_purpose = 'credit_advance' AND NOT v_actor.is_manager THEN
            RAISE EXCEPTION 'السلفة التي تصبح ديناً على الزبون يسجلها مدير الفرع فقط.'
                USING ERRCODE = 'FX403';
        END IF;
        PERFORM 1 FROM public.customers c
        WHERE c.customer_id = p_customer_id AND c.branch_id = v_actor.branch_id AND c.is_active
        FOR SHARE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'لا يوجد زبون نشط بهذا الرقم في فرعك.' USING ERRCODE = 'FX404';
        END IF;
        SELECT b.cashbox_id, b.balance, cur.currency_code INTO v_box
        FROM public.cashboxes b JOIN public.currencies cur ON cur.currency_id = b.currency_id
        WHERE b.user_id = p_actor_id AND b.branch_id = v_actor.branch_id
          AND b.currency_id = p_currency_id AND b.is_active
        FOR UPDATE OF b;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'لا يوجد لك صندوق نشط بهذه العملة.' USING ERRCODE = 'FX404';
        END IF;

        INSERT INTO public.customer_currency_balances (customer_id, currency_id, balance)
        VALUES (p_customer_id, p_currency_id, 0) ON CONFLICT DO NOTHING;
        SELECT b.balance INTO v_balance FROM public.customer_currency_balances b
        WHERE b.customer_id = p_customer_id AND b.currency_id = p_currency_id FOR UPDATE;
        IF p_purpose = 'customer_deposit' AND v_balance < 0 THEN
            RAISE EXCEPTION 'على الزبون دين قدره % %. سجّل تسديد الدين أولاً.',
                -v_balance, v_box.currency_code USING ERRCODE = 'FX409';
        ELSIF p_purpose = 'receivable_settlement' AND p_amount > -v_balance THEN
            RAISE EXCEPTION 'المبلغ أكبر من دين الزبون، وهو % %.',
                greatest(-v_balance, 0), v_box.currency_code USING ERRCODE = 'FX409';
        ELSIF p_purpose = 'customer_withdrawal' AND p_amount > v_balance THEN
            RAISE EXCEPTION 'المبلغ أكبر من رصيد الزبون، وهو % %.',
                greatest(v_balance, 0), v_box.currency_code USING ERRCODE = 'FX409';
        ELSIF p_purpose = 'credit_advance' AND v_balance > 0 THEN
            RAISE EXCEPTION 'للزبون رصيد قدره % %. اصرفه له أولاً.',
                v_balance, v_box.currency_code USING ERRCODE = 'FX409';
        END IF;
        IF NOT v_receipt AND v_box.balance < p_amount THEN
            RAISE EXCEPTION 'رصيد صندوقك غير كافٍ. المتاح: % %',
                v_box.balance, v_box.currency_code USING ERRCODE = 'FX409';
        END IF;
        v_new_balance := v_balance + CASE WHEN v_receipt THEN p_amount ELSE -p_amount END;

        SELECT account_id INTO STRICT v_cash FROM public.accounts
        WHERE account_code = '1100' AND is_active;
        SELECT account_id INTO STRICT v_customer_account FROM public.accounts
        WHERE account_code = CASE WHEN p_purpose IN ('receivable_settlement', 'credit_advance')
                                  THEN '1300' ELSE '2200' END AND is_active;
        BEGIN
            v_rate := public.get_accounting_usd_rate(
                p_currency_id, v_actor.branch_id, CURRENT_TIMESTAMP);
        EXCEPTION WHEN raise_exception THEN
            RAISE EXCEPTION 'لا يوجد سعر تقييم رسمي سارٍ لعملة % في فرعك.',
                v_box.currency_code USING ERRCODE = 'FX409';
        END;
        v_usd := round(p_amount * v_rate, 4);
        IF v_usd <= 0 THEN
            RAISE EXCEPTION 'المبلغ أصغر من أن يُسجل محاسبياً.' USING ERRCODE = 'FX400';
        END IF;

        INSERT INTO public.customer_vouchers
            (voucher_type, customer_id, amount, currency_id, branch_id, cashbox_id, created_by,
             description, idempotency_key, voucher_purpose, approved_by)
        VALUES (CASE WHEN v_receipt THEN 'receipt' ELSE 'payment' END, p_customer_id, p_amount,
                p_currency_id, v_actor.branch_id, v_box.cashbox_id, p_actor_id, p_description,
                p_idempotency_key, p_purpose,
                CASE WHEN p_purpose = 'credit_advance' THEN p_actor_id END)
        RETURNING voucher_id INTO v_voucher;
        INSERT INTO public.journal_entries
            (entry_number, branch_id, created_by, description, entry_status)
        VALUES ('FINEX-CV-' || v_voucher, v_actor.branch_id, p_actor_id,
                'Customer voucher: ' || p_purpose, 'draft')
        RETURNING entry_id INTO o_entry_id;
        INSERT INTO public.journal_entry_lines
            (entry_id, account_id, currency_id, debit, credit, exchange_rate,
             description, debit_usd, credit_usd)
        SELECT o_entry_id, l.account_id, p_currency_id,
               CASE WHEN l.is_debit THEN p_amount ELSE 0 END,
               CASE WHEN l.is_debit THEN 0 ELSE p_amount END, v_rate, l.description,
               CASE WHEN l.is_debit THEN v_usd ELSE 0 END,
               CASE WHEN l.is_debit THEN 0 ELSE v_usd END
        FROM (VALUES (1, v_cash, v_receipt, 'Cashbox'),
                     (2, v_customer_account, NOT v_receipt, 'Customer balance'))
             l (position, account_id, is_debit, description)
        ORDER BY l.position;

        v_movement := public.record_cashbox_movement(
            v_box.cashbox_id, p_actor_id, CASE WHEN v_receipt THEN 'deposit' ELSE 'withdrawal' END,
            p_amount, NULL, p_idempotency_key, 'Customer voucher ' || v_voucher);
        INSERT INTO public.cashbox_journal_links (cashbox_transaction_id, journal_entry_id)
        VALUES (v_movement, o_entry_id);
        UPDATE public.journal_entries SET entry_status = 'posted'
        WHERE entry_id = o_entry_id;

        UPDATE public.customer_currency_balances
        SET balance = v_new_balance, updated_at = now()
        WHERE customer_id = p_customer_id AND currency_id = p_currency_id;
        INSERT INTO public.customer_ledger_entries
            (voucher_id, customer_id, currency_id, delta, balance_after)
        VALUES (v_voucher, p_customer_id, p_currency_id, v_new_balance - v_balance,
                v_new_balance);
        UPDATE public.customer_vouchers
        SET voucher_status = 'posted', journal_entry_id = o_entry_id,
            cashbox_movement_id = v_movement, posted_at = now()
        WHERE voucher_id = v_voucher;
        o_already_processed := false;
    END;
    $function$
"""

ACCOUNT = """
    CREATE FUNCTION public.finex_api_customer_account(
        p_actor_id integer, p_customer_id integer, p_currency_code text,
        p_from timestamptz, p_to timestamptz, p_skip integer, p_limit integer)
    RETURNS TABLE(customer_id integer, customer_name text, balances json, entries json)
    LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
    AS $function$
    #variable_conflict use_column
    BEGIN
        -- Every employee serves the customers of the own branch (EMPLOYEE_PERMISSIONS).
        PERFORM finex_private.require_actor(p_actor_id, NULL);
        RETURN QUERY
        SELECT c.customer_id, coalesce(c.full_name_ar, c.full_name_en, '')::text,
               (SELECT json_agg(json_build_object(
                           'currency_id', cur.currency_id, 'currency_code', cur.currency_code,
                           'balance', coalesce(b.balance, 0.00)::text)
                           ORDER BY cur.exchange_priority)
                FROM public.currencies cur
                LEFT JOIN public.customer_currency_balances b
                  ON b.currency_id = cur.currency_id AND b.customer_id = c.customer_id),
               (SELECT coalesce(json_agg(p ORDER BY p.ledger_id DESC), '[]'::json) FROM (
                    SELECT l.ledger_id, v.journal_entry_id AS entry_id,
                           v.voucher_purpose AS purpose, cur.currency_code,
                           v.voucher_type = 'receipt' AS is_deposit,
                           round(v.amount, 2)::text AS amount,
                           l.balance_after::text AS balance_after,
                           v.description, l.created_at, u.full_name AS performed_by
                    FROM public.customer_ledger_entries l
                    JOIN public.customer_vouchers v ON v.voucher_id = l.voucher_id
                    JOIN public.currencies cur ON cur.currency_id = l.currency_id
                    JOIN public.users u ON u.user_id = v.created_by
                    WHERE l.customer_id = c.customer_id
                      AND (p_currency_code IS NULL OR cur.currency_code = p_currency_code)
                      AND (p_from IS NULL OR l.created_at >= p_from)
                      AND (p_to IS NULL OR l.created_at < p_to)
                    ORDER BY l.ledger_id DESC OFFSET p_skip LIMIT p_limit) p)
        FROM public.customers c
        JOIN public.users actor ON actor.user_id = p_actor_id
                               AND actor.branch_id = c.branch_id
        WHERE c.customer_id = p_customer_id;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'الزبون غير موجود في فرعك.' USING ERRCODE = 'FX404';
        END IF;
    END;
    $function$
"""

# (old, new) in the list of c7a5d2e8f413. The columns stay, so it is replaced in place.
LIST_CHANGES = (
    ("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION"),
    ("c.category_name, coalesce(x.description, y.void_reason) AS description\n",
     """CASE WHEN cv.voucher_id IS NULL THEN c.category_name
                        ELSE CASE cv.voucher_purpose
                             WHEN 'customer_deposit' THEN 'إيداع زبون'
                             WHEN 'customer_withdrawal' THEN 'سحب زبون'
                             WHEN 'receivable_settlement' THEN 'تسديد دين'
                             ELSE 'سلفة لزبون' END END AS category_name,
                   CASE WHEN cv.voucher_id IS NULL
                        THEN coalesce(x.description, y.void_reason)
                        ELSE concat_ws(' — ', coalesce(cu.full_name_ar, cu.full_name_en),
                                       cv.description) END AS description
"""),
    ("            WHERE j.entry_status = 'posted'\n",
     """            LEFT JOIN public.customer_vouchers cv ON cv.journal_entry_id = j.entry_id
            LEFT JOIN public.customers cu ON cu.customer_id = cv.customer_id
            WHERE j.entry_status = 'posted'
"""),
)

SIGNATURES = (
    "public.finex_api_post_customer_voucher(integer, integer, text, integer, numeric, uuid,"
    " text)",
    "public.finex_api_customer_account(integer, integer, text, timestamp with time zone,"
    " timestamp with time zone, integer, integer)",
)


def _changed(function: str, changes) -> str:
    for old, new in changes:
        if function.count(old) != 1:
            raise RuntimeError(f"An earlier migration has another list than expected: {old}")
        function = function.replace(old, new)
    return function


def _list_function(new: bool) -> str:
    path = Path(__file__).with_name("c7a5d2e8f413_void_an_expense.py")
    spec = importlib.util.spec_from_file_location("finex_c7a5d2e8f413", path)
    earlier = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(earlier)
    function = _changed(earlier._previous().LIST, earlier.LIST_CHANGES)
    return _changed(function, LIST_CHANGES if new else LIST_CHANGES[:1])


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    for function in (POST, ACCOUNT):
        op.execute(function)
    for signature in SIGNATURES:
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO finex_app")
    op.execute(_list_function(new=True))


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    op.execute("""
        DO $do$ BEGIN
            IF EXISTS (SELECT 1 FROM public.customer_vouchers) THEN
                RAISE EXCEPTION 'downgrade refused: there are customer vouchers';
            END IF;
        END $do$
    """)
    op.execute(_list_function(new=False))
    for signature in SIGNATURES:
        op.execute(f"DROP FUNCTION {signature}")
