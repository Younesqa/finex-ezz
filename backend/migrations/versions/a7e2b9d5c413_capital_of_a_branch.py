"""A manager sees the capital of the branch and voids a deposit that was wrong

A deposit of owner capital is 1100 / 3100, as finex_api_deposit_owner_capital() posts it.
finex_api_capital() lists those of the branch, with what remains in each currency.

finex_api_void_capital() takes one back with a reason: a second entry is the exact opposite,
at the original USD amounts, and the cash leaves the cashbox that received it, usually the
vault. It must still be there. enforce_cashbox_owner() lets a manager withdraw from the
cashbox of an employee for such a voiding only.

Downgrade refuses while there are voided deposits.

Revision ID: a7e2b9d5c413
Revises: f8c4d1a9e362
Create Date: 2027-01-02
"""
import importlib.util
from pathlib import Path
from typing import Sequence, Union

from alembic import op


revision: str = "a7e2b9d5c413"
down_revision: Union[str, Sequence[str], None] = "f8c4d1a9e362"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


TABLE = """
    CREATE TABLE public.capital_voids (
        entry_id bigint PRIMARY KEY REFERENCES public.journal_entries,
        cashbox_id integer NOT NULL REFERENCES public.cashboxes,
        amount numeric(18, 2) NOT NULL CHECK (amount > 0),
        void_entry_id bigint NOT NULL UNIQUE REFERENCES public.journal_entries,
        void_key uuid NOT NULL UNIQUE,
        voided_by integer NOT NULL REFERENCES public.users,
        voided_at timestamptz NOT NULL DEFAULT now(),
        void_reason text NOT NULL
    )
"""

# The deposits of a branch. The opposite entry debits 3100, so it is not among them.
DEPOSITS = """
    CREATE FUNCTION finex_private.capital_deposits(p_branch_id integer)
    RETURNS TABLE(entry_id bigint, cashbox_id integer, currency_id integer, amount numeric,
                  notes text, created_at timestamptz, created_by integer)
    LANGUAGE sql STABLE SET search_path = pg_catalog, public, pg_temp
    AS $function$
        SELECT j.entry_id, t.cashbox_id, l.currency_id, l.credit, t.notes, j.entry_date,
               j.created_by
        FROM public.journal_entries j
        JOIN public.journal_entry_lines l ON l.entry_id = j.entry_id AND l.credit > 0
        JOIN public.accounts a ON a.account_id = l.account_id AND a.account_code = '3100'
        JOIN public.cashbox_journal_links k ON k.journal_entry_id = j.entry_id
        JOIN public.cashbox_transactions t
          ON t.cashbox_transaction_id = k.cashbox_transaction_id
        WHERE j.branch_id = p_branch_id AND j.entry_status = 'posted'
          AND j.transaction_id IS NULL AND t.transaction_type = 'deposit'
    $function$
"""

LIST = """
    CREATE FUNCTION public.finex_api_capital(
        p_actor_id integer, p_entry_id bigint, p_skip integer, p_limit integer)
    RETURNS TABLE(totals json, deposits json)
    LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
    AS $function$
    DECLARE
        v_branch integer;
    BEGIN
        PERFORM finex_private.require_actor(p_actor_id, NULL);
        SELECT u.branch_id INTO v_branch FROM public.users u
        WHERE u.user_id = p_actor_id AND u.role = 'manager';
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Only a manager reads the capital' USING ERRCODE = '42501';
        END IF;
        RETURN QUERY
        WITH d AS MATERIALIZED (
            SELECT c.*, v.void_reason FROM finex_private.capital_deposits(v_branch) c
            LEFT JOIN public.capital_voids v ON v.entry_id = c.entry_id)
        SELECT (SELECT json_agg(json_build_object(
                           'currency_code', cur.currency_code,
                           'amount', coalesce((
                               SELECT sum(d.amount) FROM d
                               WHERE d.currency_id = cur.currency_id
                                 AND d.void_reason IS NULL), 0)::numeric(20, 2)::text)
                       ORDER BY cur.exchange_priority)
                FROM public.currencies cur),
               (SELECT coalesce(json_agg(p ORDER BY p.entry_id DESC), '[]'::json) FROM (
                    SELECT d.entry_id, owner.full_name AS cashbox_owner, cur.currency_code,
                           d.amount::numeric(20, 2)::text AS amount, d.notes, d.created_at,
                           u.full_name AS performed_by, d.void_reason
                    FROM d
                    JOIN public.currencies cur ON cur.currency_id = d.currency_id
                    JOIN public.users u ON u.user_id = d.created_by
                    JOIN public.cashboxes b ON b.cashbox_id = d.cashbox_id
                    LEFT JOIN public.users owner ON owner.user_id = b.user_id
                    WHERE p_entry_id IS NULL OR d.entry_id = p_entry_id
                    ORDER BY d.entry_id DESC OFFSET p_skip LIMIT p_limit) p);
    END;
    $function$
"""

VOID = """
    CREATE FUNCTION public.finex_api_void_capital(
        p_actor_id integer, p_entry_id bigint, p_reason text,
        OUT o_already_processed boolean)
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
    AS $function$
    DECLARE
        v_branch integer;
        v_deposit record;
        v_void public.capital_voids;
        v_box record;
        v_entry bigint;
        v_movement integer;
        v_key uuid := gen_random_uuid();
    BEGIN
        PERFORM finex_private.require_actor(p_actor_id, NULL);
        SELECT u.branch_id INTO v_branch FROM public.users u
        WHERE u.user_id = p_actor_id AND u.role = 'manager';
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Only a manager voids capital' USING ERRCODE = '42501';
        END IF;
        IF p_reason IS NULL OR length(btrim(p_reason)) NOT BETWEEN 5 AND 500 THEN
            RAISE EXCEPTION 'سبب الإلغاء مطلوب، من 5 إلى 500 حرف.' USING ERRCODE = 'FX400';
        END IF;
        SELECT d.* INTO v_deposit FROM finex_private.capital_deposits(v_branch) d
        WHERE d.entry_id = p_entry_id;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'إيداع رأس المال غير موجود في فرعك.' USING ERRCODE = 'FX404';
        END IF;
        -- Two requests to void it wait for each other here.
        SELECT b.balance, b.is_active, cur.currency_code INTO v_box
        FROM public.cashboxes b JOIN public.currencies cur ON cur.currency_id = b.currency_id
        WHERE b.cashbox_id = v_deposit.cashbox_id FOR UPDATE OF b;
        SELECT v.* INTO v_void FROM public.capital_voids v WHERE v.entry_id = p_entry_id;
        IF FOUND THEN
            IF v_void.voided_by <> p_actor_id OR v_void.void_reason <> btrim(p_reason) THEN
                RAISE EXCEPTION 'أُلغي هذا الإيداع من قبل.' USING ERRCODE = 'FX409';
            END IF;
            o_already_processed := true;
            RETURN;
        END IF;
        IF NOT v_box.is_active THEN
            RAISE EXCEPTION 'لا يمكن الإلغاء: الصندوق لم يعد نشطاً.' USING ERRCODE = 'FX409';
        END IF;
        IF v_box.balance < v_deposit.amount THEN
            RAISE EXCEPTION 'لا يمكن الإلغاء: استُعمل جزء من المبلغ، والمتاح الآن % %. أعد المبلغ أولاً.',
                v_box.balance, v_box.currency_code USING ERRCODE = 'FX409';
        END IF;

        INSERT INTO public.journal_entries
            (entry_number, branch_id, created_by, description, entry_status)
        VALUES ('CBX-' || upper(replace(v_key::text, '-', '')), v_branch, p_actor_id,
                'Voids owner capital entry ' || p_entry_id, 'draft')
        RETURNING entry_id INTO v_entry;
        INSERT INTO public.journal_entry_lines
            (entry_id, account_id, currency_id, debit, credit, exchange_rate,
             description, debit_usd, credit_usd)
        SELECT v_entry, l.account_id, l.currency_id, l.credit, l.debit, l.exchange_rate,
               l.description, l.credit_usd, l.debit_usd
        FROM public.journal_entry_lines l WHERE l.entry_id = p_entry_id ORDER BY l.line_id;
        -- Before the withdrawal: enforce_cashbox_owner() looks for it.
        INSERT INTO public.capital_voids
            (entry_id, cashbox_id, amount, void_entry_id, void_key, voided_by, void_reason)
        VALUES (p_entry_id, v_deposit.cashbox_id, v_deposit.amount, v_entry, v_key,
                p_actor_id, btrim(p_reason));
        v_movement := public.record_cashbox_movement(
            v_deposit.cashbox_id, p_actor_id, 'withdrawal', v_deposit.amount, NULL, v_key,
            'إلغاء إيداع رأس المال ' || p_entry_id);
        INSERT INTO public.cashbox_journal_links (cashbox_transaction_id, journal_entry_id)
        VALUES (v_movement, v_entry);
        UPDATE public.journal_entries SET entry_status = 'posted' WHERE entry_id = v_entry;
        o_already_processed := false;
    END;
    $function$
"""

API_FUNCTIONS = (
    "finex_api_capital(integer, bigint, integer, integer)",
    "finex_api_void_capital(integer, bigint, text)",
)

# {function: ((text before, text after), ...)}: each text occurs exactly once.
EDITS = {
    "enforce_cashbox_owner": (
        ("            RAISE EXCEPTION 'Cashbox does not belong to the employee'",
         """            -- Capital that a manager voids.
            IF NEW.transaction_id IS NULL AND NEW.transaction_type = 'withdrawal'
               AND EXISTS (SELECT 1 FROM public.capital_voids
                           WHERE cashbox_id = NEW.cashbox_id AND amount = NEW.amount
                             AND void_key = NEW.idempotency_key
                             AND voided_by = NEW.user_id) THEN
                RETURN NEW;
            END IF;

            RAISE EXCEPTION 'Cashbox does not belong to the employee'"""),
    ),
    "finex_api_list_vouchers": (
        ("THEN ct.void_reason END) AS void_reason",
         "THEN ct.void_reason END,\n"
         "                            kv.void_reason) AS void_reason"),
        ("THEN ct.entry_id END) AS voids_entry_id",
         "THEN ct.entry_id END,\n"
         "                            kw.entry_id) AS voids_entry_id"),
        ("                        ELSE 'capital' END AS kind",
         "                        WHEN kw.entry_id IS NOT NULL THEN 'capital_void'\n"
         "                        ELSE 'capital' END AS kind"),
        ("THEN coalesce(x.description, y.void_reason)",
         "THEN coalesce(x.description, y.void_reason, kw.void_reason)"),
        ("              ON j.entry_id IN (ct.entry_id, ct.void_entry_id)",
         "              ON j.entry_id IN (ct.entry_id, ct.void_entry_id)\n"
         "            LEFT JOIN public.capital_voids kv ON kv.entry_id = j.entry_id\n"
         "            LEFT JOIN public.capital_voids kw ON kw.void_entry_id = j.entry_id"),
    ),
}


def _edit_functions(reverse: bool) -> None:
    """CREATE OR REPLACE keeps the owner, the grants and SECURITY DEFINER."""
    path = next(Path(__file__).parent.glob("c5e1f8a2d394_*.py"))
    spec = importlib.util.spec_from_file_location("finex_c5e1f8a2d394", path)
    helpers = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helpers)
    for function, edits in EDITS.items():
        definition = helpers._definition(function)
        for old, new in (reversed(edits) if reverse else edits):
            definition = helpers._swap(
                definition, *((new, old) if reverse else (old, new)), function)
        helpers._run(definition)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    op.execute(TABLE)
    for statement in (DEPOSITS, LIST, VOID):
        # No driver parameters here, so that % stays as it is.
        op.get_bind().exec_driver_sql(statement.replace("%", "%%"))
    _edit_functions(reverse=False)
    op.execute("REVOKE ALL ON public.capital_voids FROM PUBLIC, finex_app")
    op.execute("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA finex_private FROM PUBLIC")
    for function in API_FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION public.{function} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{function} TO finex_app")


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    op.execute("""
        DO $do$ BEGIN
            IF EXISTS (SELECT 1 FROM public.capital_voids) THEN
                RAISE EXCEPTION 'downgrade refused: there are voided capital deposits';
            END IF;
        END $do$
    """)
    _edit_functions(reverse=True)
    for function in API_FUNCTIONS:
        op.execute(f"DROP FUNCTION public.{function}")
    op.execute("DROP FUNCTION finex_private.capital_deposits(integer)")
    op.execute("DROP TABLE public.capital_voids")
