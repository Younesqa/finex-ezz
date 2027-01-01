"""A manager moves an amount from the account of a customer to that of another one

Both customers belong to the branch of the manager, and the amount stays in its currency. No
cash moves. What a customer has is in the account 2200, what a customer owes in 1300:
    who gives       2200 is debited; nobody can give more than they have
    who receives    1300 is credited until the debt is settled, and 2200 with the rest

A manager voids it with a reason: a second entry takes the amount back, at the original USD
amount. Who received it must still have it; only a debt that it settled comes back as a debt.

The list of vouchers and the accounts of both customers show the entries.

Downgrade refuses while there are such entries.

Revision ID: d2a7f4c8e159
Revises: b9f2c7e5a314
Create Date: 2027-01-02
"""
import importlib.util
from pathlib import Path
from typing import Sequence, Union

from alembic import op


revision: str = "d2a7f4c8e159"
down_revision: Union[str, Sequence[str], None] = "b9f2c7e5a314"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


TABLE = """
    CREATE TABLE public.customer_transfers (
        customer_transfer_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        branch_id integer NOT NULL REFERENCES public.branches,
        from_customer_id integer NOT NULL REFERENCES public.customers,
        to_customer_id integer NOT NULL REFERENCES public.customers,
        currency_id integer NOT NULL REFERENCES public.currencies,
        amount numeric(18, 2) NOT NULL CHECK (amount > 0),
        -- The part that settled what the receiving customer owed.
        settled_debt numeric(18, 2) NOT NULL,
        description text,
        idempotency_key uuid NOT NULL UNIQUE,
        entry_id bigint NOT NULL UNIQUE REFERENCES public.journal_entries,
        created_by integer NOT NULL REFERENCES public.users,
        created_at timestamptz NOT NULL DEFAULT now(),
        void_entry_id bigint UNIQUE REFERENCES public.journal_entries,
        voided_by integer REFERENCES public.users,
        voided_at timestamptz,
        void_reason text,
        CONSTRAINT chk_customer_transfer_parties CHECK (from_customer_id <> to_customer_id),
        CONSTRAINT chk_customer_transfer_settled CHECK (settled_debt BETWEEN 0 AND amount),
        CONSTRAINT chk_customer_transfer_void CHECK (
            num_nulls(void_entry_id, voided_by, voided_at, void_reason) IN (0, 4))
    )
"""

# One side of an entry. The caller has locked the balance.
MOVE = """
    CREATE FUNCTION finex_private.move_customer_balance(
        p_entry_id bigint, p_customer_id integer, p_currency_id integer, p_delta numeric,
        p_rate numeric, p_usd numeric)
    RETURNS void
    LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp
    AS $function$
    DECLARE
        v_old numeric(20, 2);
        v_new numeric(20, 2);
        v_debt numeric(20, 2);
        v_debt_usd numeric(20, 4);
    BEGIN
        SELECT balance INTO STRICT v_old FROM public.customer_currency_balances
        WHERE customer_id = p_customer_id AND currency_id = p_currency_id FOR UPDATE;
        v_new := v_old + p_delta;
        -- How much of it changes what the customer owes; the rest is what the customer has.
        v_debt := abs(least(v_new, 0) - least(v_old, 0));
        v_debt_usd := CASE WHEN v_debt = abs(p_delta) THEN p_usd
                           ELSE round(v_debt * p_rate, 4) END;
        IF (v_debt > 0 AND v_debt_usd <= 0)
           OR (v_debt < abs(p_delta) AND p_usd - v_debt_usd <= 0) THEN
            RAISE EXCEPTION 'المبلغ أصغر من أن يُسجل محاسبياً.' USING ERRCODE = 'FX400';
        END IF;
        INSERT INTO public.journal_entry_lines
            (entry_id, account_id, currency_id, debit, credit, exchange_rate,
             description, debit_usd, credit_usd)
        SELECT p_entry_id, a.account_id, p_currency_id,
               CASE WHEN p_delta < 0 THEN l.amount ELSE 0 END,
               CASE WHEN p_delta < 0 THEN 0 ELSE l.amount END, p_rate,
               'Customer ' || p_customer_id,
               CASE WHEN p_delta < 0 THEN l.usd ELSE 0 END,
               CASE WHEN p_delta < 0 THEN 0 ELSE l.usd END
        FROM (VALUES ('1300', v_debt, v_debt_usd),
                     ('2200', abs(p_delta) - v_debt, p_usd - v_debt_usd)) l (code, amount, usd)
        LEFT JOIN public.accounts a ON a.account_code = l.code AND a.is_active
        WHERE l.amount > 0 ORDER BY l.code;
        UPDATE public.customer_currency_balances SET balance = v_new, updated_at = now()
        WHERE customer_id = p_customer_id AND currency_id = p_currency_id;
        INSERT INTO public.customer_ledger_entries
            (transfer_entry_id, customer_id, currency_id, delta, balance_after)
        VALUES (p_entry_id, p_customer_id, p_currency_id, p_delta, v_new);
    END;
    $function$
"""

POST = """
    CREATE FUNCTION public.finex_api_post_customer_transfer(
        p_actor_id integer, p_from_customer_id integer, p_to_customer_id integer,
        p_currency_id integer, p_amount numeric, p_idempotency_key uuid, p_description text,
        OUT o_entry_id bigint, OUT o_already_processed boolean)
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
    AS $function$
    DECLARE
        v_branch integer;
        v_code text;
        v_from numeric(20, 2);
        v_to numeric(20, 2);
        v_rate numeric;
        v_usd numeric(20, 4);
        v_same boolean;
    BEGIN
        PERFORM finex_private.require_actor(p_actor_id, NULL);
        SELECT u.branch_id INTO v_branch FROM public.users u
        WHERE u.user_id = p_actor_id AND u.role = 'manager';
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Only a manager moves balances of customers' USING ERRCODE = '42501';
        END IF;
        IF p_idempotency_key IS NULL THEN
            RAISE EXCEPTION 'مفتاح العملية مطلوب.' USING ERRCODE = 'FX400';
        END IF;
        -- NaN and Infinity are greater than any amount.
        IF p_amount IS NULL OR p_amount <= 0 OR p_amount >= 1e14
           OR p_amount <> round(p_amount, 2) THEN
            RAISE EXCEPTION 'المبلغ غير صالح.' USING ERRCODE = 'FX400';
        END IF;
        IF length(p_description) > 500 THEN
            RAISE EXCEPTION 'البيان أطول من 500 حرف.' USING ERRCODE = 'FX400';
        END IF;
        IF p_from_customer_id = p_to_customer_id THEN
            RAISE EXCEPTION 'اختر زبونين مختلفين.' USING ERRCODE = 'FX400';
        END IF;

        PERFORM pg_advisory_xact_lock(hashtextextended(p_idempotency_key::text, 0));
        SELECT t.entry_id,
               t.created_by = p_actor_id AND t.from_customer_id = p_from_customer_id
               AND t.to_customer_id = p_to_customer_id AND t.currency_id = p_currency_id
               AND t.amount = p_amount AND t.description IS NOT DISTINCT FROM p_description
        INTO o_entry_id, v_same
        FROM public.customer_transfers t WHERE t.idempotency_key = p_idempotency_key;
        o_already_processed := FOUND;
        IF (o_already_processed AND v_same IS NOT TRUE)
           OR EXISTS (SELECT 1 FROM public.cashbox_transactions
                      WHERE idempotency_key = p_idempotency_key) THEN
            RAISE EXCEPTION 'استُخدم مفتاح العملية من قبل لعملية مختلفة.'
                USING ERRCODE = 'FX412';
        END IF;
        IF o_already_processed THEN
            RETURN;
        END IF;

        -- Always in the order of the numbers, so that two opposite entries cannot block
        -- each other.
        PERFORM 1 FROM public.customers c
        WHERE c.customer_id IN (p_from_customer_id, p_to_customer_id)
          AND c.branch_id = v_branch AND c.is_active
        ORDER BY c.customer_id FOR SHARE;
        IF (SELECT count(*) FROM public.customers c
            WHERE c.customer_id IN (p_from_customer_id, p_to_customer_id)
              AND c.branch_id = v_branch AND c.is_active) <> 2 THEN
            RAISE EXCEPTION 'يجب أن يكون الزبونان نشطين وفي فرعك.' USING ERRCODE = 'FX404';
        END IF;
        SELECT cur.currency_code INTO v_code FROM public.currencies cur
        WHERE cur.currency_id = p_currency_id;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'العملة غير موجودة.' USING ERRCODE = 'FX404';
        END IF;
        INSERT INTO public.customer_currency_balances (customer_id, currency_id, balance)
        SELECT c, p_currency_id, 0
        FROM unnest(ARRAY[p_from_customer_id, p_to_customer_id]) c ORDER BY c
        ON CONFLICT DO NOTHING;
        PERFORM 1 FROM public.customer_currency_balances b
        WHERE b.customer_id IN (p_from_customer_id, p_to_customer_id)
          AND b.currency_id = p_currency_id
        ORDER BY b.customer_id FOR UPDATE;
        SELECT max(b.balance) FILTER (WHERE b.customer_id = p_from_customer_id),
               max(b.balance) FILTER (WHERE b.customer_id = p_to_customer_id)
        INTO v_from, v_to FROM public.customer_currency_balances b
        WHERE b.customer_id IN (p_from_customer_id, p_to_customer_id)
          AND b.currency_id = p_currency_id;
        IF p_amount > v_from THEN
            RAISE EXCEPTION 'المبلغ أكبر من رصيد الزبون المحوِّل، وهو % %.',
                greatest(v_from, 0), v_code USING ERRCODE = 'FX409';
        END IF;

        BEGIN
            v_rate := public.get_accounting_usd_rate(p_currency_id, v_branch, CURRENT_TIMESTAMP);
        EXCEPTION WHEN raise_exception THEN
            RAISE EXCEPTION 'لا يوجد سعر تقييم رسمي سارٍ لعملة % في فرعك.', v_code
                USING ERRCODE = 'FX409';
        END;
        v_usd := round(p_amount * v_rate, 4);

        INSERT INTO public.journal_entries
            (entry_number, branch_id, created_by, description, entry_status)
        VALUES ('CBX-' || upper(replace(gen_random_uuid()::text, '-', '')), v_branch,
                p_actor_id, 'Customer transfer', 'draft')
        RETURNING entry_id INTO o_entry_id;
        PERFORM finex_private.move_customer_balance(
            o_entry_id, p_from_customer_id, p_currency_id, -p_amount, v_rate, v_usd);
        PERFORM finex_private.move_customer_balance(
            o_entry_id, p_to_customer_id, p_currency_id, p_amount, v_rate, v_usd);
        UPDATE public.journal_entries SET entry_status = 'posted' WHERE entry_id = o_entry_id;
        INSERT INTO public.customer_transfers
            (branch_id, from_customer_id, to_customer_id, currency_id, amount, settled_debt,
             description, idempotency_key, entry_id, created_by)
        VALUES (v_branch, p_from_customer_id, p_to_customer_id, p_currency_id, p_amount,
                least(p_amount, greatest(-v_to, 0)), p_description, p_idempotency_key,
                o_entry_id, p_actor_id);
    END;
    $function$
"""

VOID = """
    CREATE FUNCTION public.finex_api_void_customer_transfer(
        p_actor_id integer, p_entry_id bigint, p_reason text,
        OUT o_already_processed boolean)
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
    AS $function$
    DECLARE
        v_branch integer;
        v_transfer public.customer_transfers;
        v_balance numeric(20, 2);
        v_rate numeric;
        v_usd numeric(20, 4);
        v_entry bigint;
    BEGIN
        PERFORM finex_private.require_actor(p_actor_id, NULL);
        SELECT u.branch_id INTO v_branch FROM public.users u
        WHERE u.user_id = p_actor_id AND u.role = 'manager';
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Only a manager voids it' USING ERRCODE = '42501';
        END IF;
        IF p_reason IS NULL OR length(btrim(p_reason)) NOT BETWEEN 5 AND 500 THEN
            RAISE EXCEPTION 'سبب الإلغاء مطلوب، من 5 إلى 500 حرف.' USING ERRCODE = 'FX400';
        END IF;
        SELECT t.* INTO v_transfer FROM public.customer_transfers t
        WHERE t.entry_id = p_entry_id AND t.branch_id = v_branch FOR UPDATE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'سند القيد غير موجود في فرعك.' USING ERRCODE = 'FX404';
        END IF;
        IF v_transfer.void_entry_id IS NOT NULL THEN
            IF v_transfer.voided_by <> p_actor_id
               OR v_transfer.void_reason <> btrim(p_reason) THEN
                RAISE EXCEPTION 'أُلغي هذا السند من قبل.' USING ERRCODE = 'FX409';
            END IF;
            o_already_processed := true;
            RETURN;
        END IF;

        PERFORM 1 FROM public.customer_currency_balances b
        WHERE b.customer_id IN (v_transfer.from_customer_id, v_transfer.to_customer_id)
          AND b.currency_id = v_transfer.currency_id
        ORDER BY b.customer_id FOR UPDATE;
        SELECT b.balance INTO STRICT v_balance FROM public.customer_currency_balances b
        WHERE b.customer_id = v_transfer.to_customer_id
          AND b.currency_id = v_transfer.currency_id;
        -- It may bring back the debt that it settled, but no other one.
        IF greatest(v_transfer.amount - v_balance, 0) - greatest(-v_balance, 0)
           > v_transfer.settled_debt THEN
            RAISE EXCEPTION 'لا يمكن الإلغاء: استعمل الزبون المستلم المبلغ أو جزءاً منه، ورصيده الآن %.',
                v_balance USING ERRCODE = 'FX409';
        END IF;

        SELECT max(l.exchange_rate), sum(l.debit_usd) INTO STRICT v_rate, v_usd
        FROM public.journal_entry_lines l WHERE l.entry_id = p_entry_id;
        INSERT INTO public.journal_entries
            (entry_number, branch_id, created_by, description, entry_status)
        VALUES ('CBX-' || upper(replace(gen_random_uuid()::text, '-', '')), v_branch,
                p_actor_id, 'Voids customer transfer entry ' || p_entry_id, 'draft')
        RETURNING entry_id INTO v_entry;
        PERFORM finex_private.move_customer_balance(
            v_entry, v_transfer.to_customer_id, v_transfer.currency_id, -v_transfer.amount,
            v_rate, v_usd);
        PERFORM finex_private.move_customer_balance(
            v_entry, v_transfer.from_customer_id, v_transfer.currency_id, v_transfer.amount,
            v_rate, v_usd);
        UPDATE public.journal_entries SET entry_status = 'posted' WHERE entry_id = v_entry;
        UPDATE public.customer_transfers
        SET void_entry_id = v_entry, voided_by = p_actor_id, voided_at = now(),
            void_reason = btrim(p_reason)
        WHERE customer_transfer_id = v_transfer.customer_transfer_id;
        o_already_processed := false;
    END;
    $function$
"""

API_FUNCTIONS = (
    "finex_api_post_customer_transfer(integer, integer, integer, integer, numeric, uuid, text)",
    "finex_api_void_customer_transfer(integer, bigint, text)",
)

# (function, text before, text after): each text occurs exactly once.
EDITS = (
    ("finex_api_list_vouchers",
     "CASE WHEN ob.entry_id = j.entry_id\n"
     "                                                THEN ob.void_reason END) AS void_reason",
     "CASE WHEN ob.entry_id = j.entry_id\n"
     "                                                THEN ob.void_reason END,\n"
     "                            CASE WHEN ct.entry_id = j.entry_id\n"
     "                                 THEN ct.void_reason END) AS void_reason"),
    ("finex_api_list_vouchers",
     "THEN ob.entry_id END) AS voids_entry_id",
     "THEN ob.entry_id END,\n"
     "                            CASE WHEN ct.void_entry_id = j.entry_id\n"
     "                                 THEN ct.entry_id END) AS voids_entry_id"),
    ("finex_api_list_vouchers",
     "CASE WHEN cl.closing_id IS NOT NULL THEN 'closing_difference'",
     """CASE WHEN ct.entry_id = j.entry_id THEN 'customer_transfer'
                        WHEN ct.void_entry_id = j.entry_id THEN 'customer_transfer_void'
                        WHEN cl.closing_id IS NOT NULL THEN 'closing_difference'"""),
    ("finex_api_list_vouchers",
     """CASE WHEN cl.closing_id IS NOT NULL
                        THEN concat_ws(""",
     """CASE WHEN ct.customer_transfer_id IS NOT NULL
                        THEN (SELECT concat_ws(' — ',
                                  'من ' || coalesce(f.full_name_ar, f.full_name_en, '') ||
                                  ' إلى ' || coalesce(t.full_name_ar, t.full_name_en, ''),
                                  ct.amount || ' ' || cur.currency_code,
                                  CASE WHEN ct.entry_id = j.entry_id THEN ct.description
                                       ELSE ct.void_reason END)
                              FROM public.customers f, public.customers t,
                                   public.currencies cur
                              WHERE f.customer_id = ct.from_customer_id
                                AND t.customer_id = ct.to_customer_id
                                AND cur.currency_id = ct.currency_id)
                        WHEN cl.closing_id IS NOT NULL
                        THEN concat_ws("""),
    ("finex_api_list_vouchers",
     "            LEFT JOIN public.cashbox_closings cl ON cl.entry_id = j.entry_id",
     """            LEFT JOIN public.cashbox_closings cl ON cl.entry_id = j.entry_id
            LEFT JOIN public.customer_transfers ct
              ON j.entry_id IN (ct.entry_id, ct.void_entry_id)"""),
    # It moves no cash, so no movement leads to it.
    ("finex_api_list_vouchers",
     "              AND EXISTS (\n",
     "              AND (ct.customer_transfer_id IS NOT NULL\n"
     "                   AND (v_actor.is_manager OR j.created_by = p_actor_id)\n"
     "                   OR EXISTS (\n"),
    ("finex_api_list_vouchers",
     "OR cl.user_id = p_actor_id))",
     "OR cl.user_id = p_actor_id)))"),
    ("finex_api_list_vouchers",
     "SELECT v.entry_id, v.kind, v.entry_date, m.movements,",
     "SELECT v.entry_id, v.kind, v.entry_date, coalesce(m.movements, '[]'::json),"),
    ("finex_api_list_vouchers",
     "tx.transfer_reference::text, m.performed_by,",
     """tx.transfer_reference::text,
               coalesce(m.performed_by, (
                   SELECT w.full_name::text FROM public.journal_entries e
                   JOIN public.users w ON w.user_id = e.created_by
                   WHERE e.entry_id = v.entry_id)),"""),
    ("finex_api_customer_account",
     "coalesce(v.journal_entry_id, l.opening_entry_id) AS entry_id",
     "coalesce(v.journal_entry_id, l.opening_entry_id,\n"
     "                                    l.transfer_entry_id) AS entry_id"),
    ("finex_api_customer_account",
     "THEN v.voucher_purpose\n",
     """THEN v.voucher_purpose
                                WHEN l.transfer_entry_id = ct.void_entry_id THEN 'transfer_void'
                                WHEN ct.from_customer_id = l.customer_id THEN 'transfer_out'
                                WHEN ct.to_customer_id = l.customer_id THEN 'transfer_in'
"""),
    ("finex_api_customer_account",
     "THEN v.description\n",
     """THEN v.description
                                WHEN ct.customer_transfer_id IS NOT NULL
                                THEN (SELECT concat_ws(' — ',
                                          CASE WHEN ct.from_customer_id = l.customer_id
                                               THEN 'إلى ' ELSE 'من ' END
                                          || coalesce(p.full_name_ar, p.full_name_en, ''),
                                          CASE WHEN l.transfer_entry_id = ct.entry_id
                                               THEN ct.description ELSE ct.void_reason END)
                                      FROM public.customers p
                                      WHERE p.customer_id = CASE
                                            WHEN ct.from_customer_id = l.customer_id
                                            THEN ct.to_customer_id
                                            ELSE ct.from_customer_id END)
"""),
    ("finex_api_customer_account",
     "                      ON l.opening_entry_id IN (o.entry_id, o.void_entry_id)\n",
     """                      ON l.opening_entry_id IN (o.entry_id, o.void_entry_id)
                    LEFT JOIN public.customer_transfers ct
                      ON l.transfer_entry_id IN (ct.entry_id, ct.void_entry_id)
"""),
    ("finex_api_customer_account",
     "                         v.created_by, CASE WHEN l.opening_entry_id",
     "                         v.created_by, CASE WHEN l.transfer_entry_id = ct.entry_id\n"
     "                                            THEN ct.created_by ELSE ct.voided_by END,\n"
     "                         CASE WHEN l.opening_entry_id"),
)


def _edit_functions(reverse: bool) -> None:
    """CREATE OR REPLACE keeps the owner, the grants and SECURITY DEFINER."""
    path = next(Path(__file__).parent.glob("c5e1f8a2d394_*.py"))
    spec = importlib.util.spec_from_file_location("finex_c5e1f8a2d394", path)
    helpers = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helpers)
    for function in ("finex_api_list_vouchers", "finex_api_customer_account"):
        definition = helpers._definition(function)
        # Together: some of them are valid SQL only with the others.
        for name, old, new in (reversed(EDITS) if reverse else EDITS):
            if name == function:
                definition = helpers._swap(
                    definition, *((new, old) if reverse else (old, new)), function)
        helpers._run(definition)


def _set_source(*columns: str) -> None:
    op.execute("ALTER TABLE public.customer_ledger_entries"
               " DROP CONSTRAINT chk_customer_ledger_source")
    op.execute(f"""
        ALTER TABLE public.customer_ledger_entries ADD CONSTRAINT chk_customer_ledger_source
            CHECK (num_nonnulls({', '.join(columns)}) = 1)
    """)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    op.execute(TABLE)
    op.execute("CREATE INDEX ix_customer_transfers_branch ON public.customer_transfers"
               " (branch_id, customer_transfer_id)")
    op.execute("""
        ALTER TABLE public.customer_ledger_entries
            ADD COLUMN transfer_entry_id bigint
                CONSTRAINT customer_ledger_transfer_fkey REFERENCES public.journal_entries,
            ADD CONSTRAINT customer_ledger_transfer_key UNIQUE (transfer_entry_id, customer_id)
    """)
    _set_source("voucher_id", "opening_entry_id", "transfer_entry_id")
    for statement in (MOVE, POST, VOID):
        # No driver parameters here, so that % stays as it is.
        op.get_bind().exec_driver_sql(statement.replace("%", "%%"))
    _edit_functions(reverse=False)
    op.execute("REVOKE ALL ON public.customer_transfers FROM PUBLIC, finex_app")
    op.execute("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA finex_private FROM PUBLIC")
    for function in API_FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION public.{function} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{function} TO finex_app")


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    op.execute("""
        DO $do$ BEGIN
            IF EXISTS (SELECT 1 FROM public.customer_transfers) THEN
                RAISE EXCEPTION 'downgrade refused: there are customer transfers';
            END IF;
        END $do$
    """)
    _edit_functions(reverse=True)
    for function in API_FUNCTIONS:
        op.execute(f"DROP FUNCTION public.{function}")
    op.execute("DROP FUNCTION finex_private.move_customer_balance("
               "bigint, integer, integer, numeric, numeric, numeric)")
    _set_source("voucher_id", "opening_entry_id")
    op.execute("ALTER TABLE public.customer_ledger_entries DROP COLUMN transfer_entry_id")
    op.execute("DROP TABLE public.customer_transfers")
