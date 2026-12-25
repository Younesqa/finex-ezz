"""A manager records what existed before the system: opening balances

An opening balance is the cash that was already in the cashbox of an employee, or what a
customer of the branch already had (above zero) or owed (below zero). A manager records it
for the own branch, against the new account 3200 - Opening Balances:
    cashbox           1100 / 3200, with a deposit into the cashbox
    customer credit   3200 / 2200, no cash moves
    customer debt     1300 / 3200, no cash moves
Each cashbox, and each customer in each currency, has one opening balance that is not voided.
That is also why repeating a request cannot post twice.

A manager voids it with a reason: a second entry is the exact opposite, at the original USD
amounts. The cash must still be in the cashbox, and the balance of the customer must still
contain the amount. Afterwards the opening balance can be recorded again.

enforce_cashbox_owner() lets a manager withdraw from the cashbox of an employee for such a
voiding only. The list of vouchers and the account of a customer show opening balances.

Downgrade refuses while there are opening balances.

Revision ID: f7d3a9c1e584
Revises: e2c8b5f7a936
Create Date: 2026-12-25
"""
import importlib.util
from pathlib import Path
from typing import Sequence, Union

from alembic import op


revision: str = "f7d3a9c1e584"
down_revision: Union[str, Sequence[str], None] = "e2c8b5f7a936"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


TABLE = """
    CREATE TABLE public.opening_balances (
        opening_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        branch_id integer NOT NULL REFERENCES public.branches,
        cashbox_id integer REFERENCES public.cashboxes,
        customer_id integer REFERENCES public.customers,
        currency_id integer NOT NULL REFERENCES public.currencies,
        amount numeric(18, 2) NOT NULL,
        description text,
        entry_id bigint NOT NULL UNIQUE REFERENCES public.journal_entries,
        created_by integer NOT NULL REFERENCES public.users,
        created_at timestamptz NOT NULL DEFAULT now(),
        void_entry_id bigint UNIQUE REFERENCES public.journal_entries,
        void_key uuid UNIQUE,
        voided_by integer REFERENCES public.users,
        voided_at timestamptz,
        void_reason text,
        CONSTRAINT chk_opening_target CHECK (num_nonnulls(cashbox_id, customer_id) = 1),
        CONSTRAINT chk_opening_amount CHECK (
            amount > 0 OR (amount < 0 AND customer_id IS NOT NULL)),
        CONSTRAINT chk_opening_void CHECK (
            num_nulls(void_entry_id, void_key, voided_by, voided_at, void_reason) IN (0, 5))
    )
"""

INDEXES = (
    "CREATE UNIQUE INDEX uq_opening_cashbox ON public.opening_balances (cashbox_id)"
    " WHERE void_entry_id IS NULL",
    "CREATE UNIQUE INDEX uq_opening_customer ON public.opening_balances"
    " (customer_id, currency_id) WHERE void_entry_id IS NULL",
    "CREATE INDEX ix_opening_branch ON public.opening_balances (branch_id, opening_id)",
)

POST = """
    CREATE FUNCTION public.finex_api_post_opening_balance(
        p_actor_id integer, p_cashbox_id integer, p_customer_id integer,
        p_currency_id integer, p_amount numeric, p_description text,
        OUT o_entry_id bigint)
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
    AS $function$
    DECLARE
        v_branch integer;
        v_currency integer := p_currency_id;
        v_code text;
        v_balance numeric(20, 2);
        v_size numeric := abs(p_amount);
        v_target bigint;
        v_equity bigint;
        v_rate numeric;
        v_usd numeric(20, 4);
        v_movement integer;
        v_key uuid := gen_random_uuid();
    BEGIN
        PERFORM finex_private.require_actor(p_actor_id, NULL);
        SELECT u.branch_id INTO v_branch FROM public.users u
        WHERE u.user_id = p_actor_id AND u.role = 'manager';
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Only a manager records opening balances' USING ERRCODE = '42501';
        END IF;
        IF num_nonnulls(p_cashbox_id, p_customer_id) <> 1 THEN
            RAISE EXCEPTION 'اختر صندوقاً أو زبوناً.' USING ERRCODE = 'FX400';
        END IF;
        -- NaN and Infinity are greater than any amount.
        IF p_amount IS NULL OR v_size = 0 OR v_size >= 1e14 OR p_amount <> round(p_amount, 2)
           OR (p_amount < 0 AND p_customer_id IS NULL) THEN
            RAISE EXCEPTION 'المبلغ غير صالح.' USING ERRCODE = 'FX400';
        END IF;
        IF length(p_description) > 500 THEN
            RAISE EXCEPTION 'البيان أطول من 500 حرف.' USING ERRCODE = 'FX400';
        END IF;

        IF p_cashbox_id IS NOT NULL THEN
            SELECT b.currency_id INTO v_currency FROM public.cashboxes b
            WHERE b.cashbox_id = p_cashbox_id AND b.branch_id = v_branch AND b.is_active
              AND b.user_id IS NOT NULL
            FOR UPDATE;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'لا يوجد صندوق نشط بهذا الرقم في فرعك.' USING ERRCODE = 'FX404';
            END IF;
        ELSE
            PERFORM 1 FROM public.customers c
            WHERE c.customer_id = p_customer_id AND c.branch_id = v_branch AND c.is_active
            FOR SHARE;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'لا يوجد زبون نشط بهذا الرقم في فرعك.' USING ERRCODE = 'FX404';
            END IF;
        END IF;
        SELECT cur.currency_code INTO v_code FROM public.currencies cur
        WHERE cur.currency_id = v_currency;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'العملة غير موجودة.' USING ERRCODE = 'FX404';
        END IF;
        IF p_customer_id IS NOT NULL THEN
            INSERT INTO public.customer_currency_balances (customer_id, currency_id, balance)
            VALUES (p_customer_id, v_currency, 0) ON CONFLICT DO NOTHING;
            SELECT b.balance INTO v_balance FROM public.customer_currency_balances b
            WHERE b.customer_id = p_customer_id AND b.currency_id = v_currency FOR UPDATE;
        END IF;
        IF EXISTS (SELECT 1 FROM public.opening_balances o
                   WHERE o.void_entry_id IS NULL
                     AND (o.cashbox_id = p_cashbox_id
                          OR (o.customer_id = p_customer_id AND o.currency_id = v_currency))) THEN
            RAISE EXCEPTION 'سُجّل رصيد افتتاحي بعملة % من قبل. ألغه أولاً لتصحيحه.', v_code
                USING ERRCODE = 'FX409';
        END IF;
        IF v_balance * p_amount < 0 THEN
            RAISE EXCEPTION 'للزبون حركات بعكس هذا الرصيد: % الآن % %. سوِّها أولاً.',
                CASE WHEN v_balance > 0 THEN 'له' ELSE 'عليه' END, abs(v_balance), v_code
                USING ERRCODE = 'FX409';
        END IF;

        SELECT account_id INTO STRICT v_target FROM public.accounts
        WHERE account_code = CASE WHEN p_cashbox_id IS NOT NULL THEN '1100'
                                  WHEN p_amount > 0 THEN '2200' ELSE '1300' END AND is_active;
        SELECT account_id INTO STRICT v_equity FROM public.accounts
        WHERE account_code = '3200' AND is_active;
        BEGIN
            v_rate := public.get_accounting_usd_rate(v_currency, v_branch, CURRENT_TIMESTAMP);
        EXCEPTION WHEN raise_exception THEN
            RAISE EXCEPTION 'لا يوجد سعر تقييم رسمي سارٍ لعملة % في فرعك.', v_code
                USING ERRCODE = 'FX409';
        END;
        v_usd := round(v_size * v_rate, 4);
        IF v_usd <= 0 THEN
            RAISE EXCEPTION 'المبلغ أصغر من أن يُسجل محاسبياً.' USING ERRCODE = 'FX400';
        END IF;

        INSERT INTO public.journal_entries
            (entry_number, branch_id, created_by, description, entry_status)
        VALUES ('CBX-' || upper(replace(v_key::text, '-', '')), v_branch, p_actor_id,
                'Opening balance', 'draft')
        RETURNING entry_id INTO o_entry_id;
        -- What the customer already had is a debt of the branch; the others are assets.
        INSERT INTO public.journal_entry_lines
            (entry_id, account_id, currency_id, debit, credit, exchange_rate,
             description, debit_usd, credit_usd)
        SELECT o_entry_id, l.account_id, v_currency,
               CASE WHEN l.is_debit THEN v_size ELSE 0 END,
               CASE WHEN l.is_debit THEN 0 ELSE v_size END, v_rate, 'Opening balance',
               CASE WHEN l.is_debit THEN v_usd ELSE 0 END,
               CASE WHEN l.is_debit THEN 0 ELSE v_usd END
        FROM (VALUES (1, v_target, p_cashbox_id IS NOT NULL OR p_amount < 0),
                     (2, v_equity, p_cashbox_id IS NULL AND p_amount > 0))
             l (position, account_id, is_debit)
        ORDER BY l.position;
        IF p_cashbox_id IS NOT NULL THEN
            v_movement := public.record_cashbox_movement(
                p_cashbox_id, p_actor_id, 'deposit', p_amount, NULL, v_key, 'رصيد افتتاحي');
            INSERT INTO public.cashbox_journal_links (cashbox_transaction_id, journal_entry_id)
            VALUES (v_movement, o_entry_id);
        END IF;
        UPDATE public.journal_entries SET entry_status = 'posted' WHERE entry_id = o_entry_id;

        INSERT INTO public.opening_balances
            (branch_id, cashbox_id, customer_id, currency_id, amount, description, entry_id,
             created_by)
        VALUES (v_branch, p_cashbox_id, p_customer_id, v_currency, p_amount, p_description,
                o_entry_id, p_actor_id);
        IF p_customer_id IS NOT NULL THEN
            UPDATE public.customer_currency_balances
            SET balance = v_balance + p_amount, updated_at = now()
            WHERE customer_id = p_customer_id AND currency_id = v_currency;
            INSERT INTO public.customer_ledger_entries
                (opening_entry_id, customer_id, currency_id, delta, balance_after)
            VALUES (o_entry_id, p_customer_id, v_currency, p_amount, v_balance + p_amount);
        END IF;
    END;
    $function$
"""

VOID = """
    CREATE FUNCTION public.finex_api_void_opening_balance(
        p_actor_id integer, p_entry_id bigint, p_reason text,
        OUT o_already_processed boolean)
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
    AS $function$
    DECLARE
        v_branch integer;
        v_opening record;
        v_balance numeric(20, 2);
        v_box_is_active boolean;
        v_entry bigint;
        v_movement integer;
        v_key uuid := gen_random_uuid();
    BEGIN
        PERFORM finex_private.require_actor(p_actor_id, NULL);
        SELECT u.branch_id INTO v_branch FROM public.users u
        WHERE u.user_id = p_actor_id AND u.role = 'manager';
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Only a manager voids opening balances' USING ERRCODE = '42501';
        END IF;
        IF p_reason IS NULL OR length(btrim(p_reason)) NOT BETWEEN 5 AND 500 THEN
            RAISE EXCEPTION 'سبب الإلغاء مطلوب، من 5 إلى 500 حرف.' USING ERRCODE = 'FX400';
        END IF;

        SELECT o.* INTO v_opening FROM public.opening_balances o
        WHERE o.entry_id = p_entry_id AND o.branch_id = v_branch;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'الرصيد الافتتاحي غير موجود في فرعك.' USING ERRCODE = 'FX404';
        END IF;
        -- The balance is locked before the opening balance, as when it is recorded.
        IF v_opening.cashbox_id IS NOT NULL THEN
            SELECT b.balance, b.is_active INTO v_balance, v_box_is_active
            FROM public.cashboxes b WHERE b.cashbox_id = v_opening.cashbox_id FOR UPDATE;
        ELSE
            SELECT b.balance INTO v_balance FROM public.customer_currency_balances b
            WHERE b.customer_id = v_opening.customer_id
              AND b.currency_id = v_opening.currency_id FOR UPDATE;
        END IF;
        SELECT o.* INTO v_opening FROM public.opening_balances o
        WHERE o.entry_id = p_entry_id FOR UPDATE;
        IF v_opening.void_entry_id IS NOT NULL THEN
            IF v_opening.voided_by <> p_actor_id OR v_opening.void_reason <> btrim(p_reason) THEN
                RAISE EXCEPTION 'أُلغي هذا الرصيد الافتتاحي من قبل.' USING ERRCODE = 'FX409';
            END IF;
            o_already_processed := true;
            RETURN;
        END IF;
        IF NOT v_box_is_active THEN
            RAISE EXCEPTION 'لا يمكن الإلغاء: الصندوق لم يعد نشطاً.' USING ERRCODE = 'FX409';
        END IF;
        IF (v_balance - v_opening.amount) * sign(v_opening.amount) < 0 THEN
            RAISE EXCEPTION 'لا يمكن الإلغاء: استُعمل جزء من الرصيد الافتتاحي، والرصيد الآن %.',
                v_balance USING ERRCODE = 'FX409';
        END IF;

        INSERT INTO public.journal_entries
            (entry_number, branch_id, created_by, description, entry_status)
        VALUES ('CBX-' || upper(replace(v_key::text, '-', '')), v_branch, p_actor_id,
                'Voids opening balance entry ' || p_entry_id, 'draft')
        RETURNING entry_id INTO v_entry;
        INSERT INTO public.journal_entry_lines
            (entry_id, account_id, currency_id, debit, credit, exchange_rate,
             description, debit_usd, credit_usd)
        SELECT v_entry, l.account_id, l.currency_id, l.credit, l.debit, l.exchange_rate,
               l.description, l.credit_usd, l.debit_usd
        FROM public.journal_entry_lines l WHERE l.entry_id = p_entry_id ORDER BY l.line_id;
        -- Before the withdrawal: enforce_cashbox_owner() looks for it.
        UPDATE public.opening_balances
        SET void_entry_id = v_entry, void_key = v_key, voided_by = p_actor_id,
            voided_at = now(), void_reason = btrim(p_reason)
        WHERE opening_id = v_opening.opening_id;

        IF v_opening.cashbox_id IS NOT NULL THEN
            v_movement := public.record_cashbox_movement(
                v_opening.cashbox_id, p_actor_id, 'withdrawal', v_opening.amount, NULL, v_key,
                'إلغاء الرصيد الافتتاحي ' || p_entry_id);
            INSERT INTO public.cashbox_journal_links (cashbox_transaction_id, journal_entry_id)
            VALUES (v_movement, v_entry);
        ELSE
            UPDATE public.customer_currency_balances
            SET balance = v_balance - v_opening.amount, updated_at = now()
            WHERE customer_id = v_opening.customer_id AND currency_id = v_opening.currency_id;
            INSERT INTO public.customer_ledger_entries
                (opening_entry_id, customer_id, currency_id, delta, balance_after)
            VALUES (v_entry, v_opening.customer_id, v_opening.currency_id, -v_opening.amount,
                    v_balance - v_opening.amount);
        END IF;
        UPDATE public.journal_entries SET entry_status = 'posted' WHERE entry_id = v_entry;
        o_already_processed := false;
    END;
    $function$
"""

OPENINGS = """
    CREATE FUNCTION public.finex_api_list_opening_balances(
        p_actor_id integer, p_entry_id bigint, p_skip integer, p_limit integer)
    RETURNS TABLE(entry_id bigint, is_cashbox boolean, name text, currency_code text,
                  amount numeric, description text, created_at timestamptz,
                  performed_by text, void_reason text)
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
            RAISE EXCEPTION 'Only a manager reads opening balances' USING ERRCODE = '42501';
        END IF;
        RETURN QUERY
        SELECT o.entry_id, o.cashbox_id IS NOT NULL,
               coalesce(owner.full_name, c.full_name_ar, c.full_name_en, '')::text,
               cur.currency_code::text, o.amount, o.description, o.created_at,
               u.full_name::text, o.void_reason
        FROM public.opening_balances o
        JOIN public.currencies cur ON cur.currency_id = o.currency_id
        JOIN public.users u ON u.user_id = o.created_by
        LEFT JOIN public.cashboxes b ON b.cashbox_id = o.cashbox_id
        LEFT JOIN public.users owner ON owner.user_id = b.user_id
        LEFT JOIN public.customers c ON c.customer_id = o.customer_id
        WHERE o.branch_id = v_branch AND (p_entry_id IS NULL OR o.entry_id = p_entry_id)
        ORDER BY o.opening_id DESC OFFSET p_skip LIMIT p_limit;
    END;
    $function$
"""

# (old, new) in the list of e2c8b5f7a936
LIST_CHANGES = (
    ("x.void_reason, y.journal_entry_id AS voids_entry_id,\n                   CASE ",
     """coalesce(x.void_reason, CASE WHEN ob.entry_id = j.entry_id
                                                THEN ob.void_reason END) AS void_reason,
                   coalesce(y.journal_entry_id, CASE WHEN ob.void_entry_id = j.entry_id
                                                     THEN ob.entry_id END) AS voids_entry_id,
                   CASE WHEN ob.entry_id = j.entry_id THEN 'opening_balance'
                        WHEN ob.void_entry_id = j.entry_id THEN 'opening_void'
                        """),
    ("CASE WHEN cv.voucher_id IS NULL\n                        THEN coalesce(",
     """CASE WHEN ob.opening_id IS NOT NULL
                        THEN concat_ws(' — ', 'صندوق ' || (
                                 SELECT w.full_name FROM public.cashboxes obb
                                 JOIN public.users w ON w.user_id = obb.user_id
                                 WHERE obb.cashbox_id = ob.cashbox_id),
                             CASE WHEN ob.entry_id = j.entry_id THEN ob.description
                                  ELSE ob.void_reason END)
                        WHEN cv.voucher_id IS NULL
                        THEN coalesce("""),
    ("            WHERE j.entry_status = 'posted'\n",
     """            LEFT JOIN public.opening_balances ob
              ON j.entry_id IN (ob.entry_id, ob.void_entry_id)
            WHERE j.entry_status = 'posted'
"""),
)

# (old, new) in the account of e2c8b5f7a936. What changes the balance is no longer always a
# voucher.
ACCOUNT_CHANGES = (
    ("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION"),
    ("v.journal_entry_id AS entry_id,\n                           v.voucher_purpose AS purpose,",
     """coalesce(v.journal_entry_id, l.opening_entry_id) AS entry_id,
                           CASE WHEN v.voucher_id IS NOT NULL THEN v.voucher_purpose
                                WHEN l.opening_entry_id = o.entry_id THEN 'opening_balance'
                                ELSE 'opening_void' END AS purpose,"""),
    ("v.voucher_type = 'receipt' AS is_deposit", "l.delta > 0 AS is_deposit"),
    ("round(v.amount, 2)::text", "abs(l.delta)::text"),
    ("                           v.description, l.created_at",
     """                           CASE WHEN v.voucher_id IS NOT NULL THEN v.description
                                WHEN l.opening_entry_id = o.entry_id THEN o.description
                                ELSE o.void_reason END AS description, l.created_at"""),
    ("                    JOIN public.customer_vouchers v ON v.voucher_id = l.voucher_id\n",
     """                    LEFT JOIN public.customer_vouchers v ON v.voucher_id = l.voucher_id
                    LEFT JOIN public.opening_balances o
                      ON l.opening_entry_id IN (o.entry_id, o.void_entry_id)
"""),
    ("u.user_id = v.created_by",
     """u.user_id = coalesce(
                         v.created_by, CASE WHEN l.opening_entry_id = o.entry_id
                                            THEN o.created_by ELSE o.voided_by END)"""),
)

# The rule of f6c2d8a15b90, and what is added to it.
OWNER = """
        CREATE OR REPLACE FUNCTION public.enforce_cashbox_owner() RETURNS trigger
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path TO 'pg_catalog', 'public', 'pg_temp'
        AS $function$
        DECLARE
            v_owner integer;
        BEGIN
            SELECT user_id INTO v_owner
            FROM public.cashboxes WHERE cashbox_id = NEW.cashbox_id;
            IF v_owner = NEW.user_id THEN
                RETURN NEW;
            END IF;

            -- Previous branch cashboxes keep accepting movements without a transaction.
            IF v_owner IS NULL AND NEW.transaction_id IS NULL THEN
                RETURN NEW;
            END IF;

            -- Owner capital that a manager deposits. Customer vouchers also have no
            -- transaction, but their cash belongs in the cashbox of whoever took it.
            IF NEW.transaction_id IS NULL AND NEW.transaction_type = 'deposit'
               AND EXISTS (SELECT 1 FROM public.users
                           WHERE user_id = NEW.user_id AND role = 'manager' AND is_active)
               AND NOT EXISTS (SELECT 1 FROM public.customer_vouchers
                               WHERE idempotency_key = NEW.idempotency_key) THEN
                RETURN NEW;
            END IF;
%s
            RAISE EXCEPTION 'Cashbox does not belong to the employee'
                USING ERRCODE = '42501';
        END;
        $function$
"""
OWNER_VOIDING = """
            -- An opening balance that a manager voids.
            IF NEW.transaction_id IS NULL AND NEW.transaction_type = 'withdrawal'
               AND EXISTS (SELECT 1 FROM public.opening_balances
                           WHERE cashbox_id = NEW.cashbox_id AND amount = NEW.amount
                             AND void_key = NEW.idempotency_key
                             AND voided_by = NEW.user_id) THEN
                RETURN NEW;
            END IF;
"""

SIGNATURES = (
    "public.finex_api_post_opening_balance(integer, integer, integer, integer, numeric, text)",
    "public.finex_api_void_opening_balance(integer, bigint, text)",
    "public.finex_api_list_opening_balances(integer, bigint, integer, integer)",
)


def _replace_reads(new: bool) -> None:
    path = Path(__file__).with_name("e2c8b5f7a936_customer_vouchers.py")
    spec = importlib.util.spec_from_file_location("finex_e2c8b5f7a936", path)
    earlier = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(earlier)
    vouchers = earlier._list_function(new=True)
    op.execute(earlier._changed(vouchers, LIST_CHANGES) if new else vouchers)
    op.execute(earlier._changed(earlier.ACCOUNT, ACCOUNT_CHANGES if new
                                else ACCOUNT_CHANGES[:1]))


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    op.execute("""
        INSERT INTO public.accounts (account_code, account_name, account_type,
                                     parent_account_id)
        SELECT '3200', 'Opening Balances', 'equity', account_id
        FROM public.accounts WHERE account_code = '3000'
    """)
    op.execute(TABLE)
    for index in INDEXES:
        op.execute(index)
    op.execute("REVOKE ALL ON public.opening_balances FROM PUBLIC, finex_app")
    op.execute("""
        ALTER TABLE public.customer_ledger_entries
            ALTER COLUMN voucher_id DROP NOT NULL,
            ADD COLUMN opening_entry_id bigint
                CONSTRAINT customer_ledger_opening_key UNIQUE
                CONSTRAINT customer_ledger_opening_fkey REFERENCES public.journal_entries,
            ADD CONSTRAINT chk_customer_ledger_source CHECK (
                num_nonnulls(voucher_id, opening_entry_id) = 1)
    """)
    op.execute(OWNER % OWNER_VOIDING)
    for function in (POST, VOID, OPENINGS):
        op.execute(function)
    for signature in SIGNATURES:
        op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO finex_app")
    _replace_reads(new=True)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    op.execute("""
        DO $do$ BEGIN
            IF EXISTS (SELECT 1 FROM public.opening_balances) THEN
                RAISE EXCEPTION 'downgrade refused: there are opening balances';
            END IF;
        END $do$
    """)
    _replace_reads(new=False)
    for signature in SIGNATURES:
        op.execute(f"DROP FUNCTION {signature}")
    op.execute(OWNER % "")
    op.execute("""
        ALTER TABLE public.customer_ledger_entries
            DROP COLUMN opening_entry_id,
            ALTER COLUMN voucher_id SET NOT NULL
    """)
    op.execute("DROP TABLE public.opening_balances")
    op.execute("DELETE FROM public.accounts WHERE account_code = '3200'")
