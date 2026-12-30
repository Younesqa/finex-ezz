"""A manager can void an expense that was paid by mistake

finex_api_void_expense() lets a manager of the branch void an expense or a tax, with a
reason. In one step the amount goes back into the cashbox that paid it, and a second entry
is posted that is the exact opposite of the first, also in USD, so that both together are
zero. It carries the date of the voiding: closed days do not change.

The first entry and the expense stay as they were; the expense only remembers who voided it,
when, why and with which entry. An expense is voided once, and the voiding cannot be undone:
whoever voided by mistake pays the expense again.

finex_api_list_vouchers() shows the second entry as expense_void, and with each expense
whether it was voided. An employee also sees the voiding of the own expenses.

Downgrade refuses while there are voided expenses.

Revision ID: c7a5d2e8f413
Revises: b8e3f1a6c924
Create Date: 2026-12-25
"""
import importlib.util
from pathlib import Path
from typing import Sequence, Union

from alembic import op


revision: str = "c7a5d2e8f413"
down_revision: Union[str, Sequence[str], None] = "b8e3f1a6c924"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


VOID = """
    CREATE FUNCTION public.finex_api_void_expense(
        p_actor_id integer, p_entry_id bigint, p_reason text,
        OUT o_already_processed boolean)
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
    AS $function$
    DECLARE
        v_branch integer;
        v_expense record;
        v_entry bigint;
        v_movement integer;
        -- Not derived from the expense, or somebody could use the key up beforehand.
        v_key uuid := gen_random_uuid();
    BEGIN
        PERFORM finex_private.require_actor(p_actor_id, NULL);
        SELECT u.branch_id INTO v_branch FROM public.users u
        WHERE u.user_id = p_actor_id AND u.role = 'manager';
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Only a manager voids expenses' USING ERRCODE = '42501';
        END IF;
        IF p_reason IS NULL OR length(btrim(p_reason)) NOT BETWEEN 5 AND 500 THEN
            RAISE EXCEPTION 'سبب الإلغاء مطلوب، من 5 إلى 500 حرف.' USING ERRCODE = 'FX400';
        END IF;

        SELECT x.*, b.is_active AS box_is_active INTO v_expense
        FROM public.expenses x JOIN public.cashboxes b ON b.cashbox_id = x.cashbox_id
        WHERE x.journal_entry_id = p_entry_id AND x.branch_id = v_branch
        FOR UPDATE OF x;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'السند غير موجود في فرعك.' USING ERRCODE = 'FX404';
        END IF;
        IF v_expense.void_entry_id IS NOT NULL THEN
            IF v_expense.voided_by <> p_actor_id OR v_expense.void_reason <> btrim(p_reason) THEN
                RAISE EXCEPTION 'أُلغي هذا السند من قبل.' USING ERRCODE = 'FX409';
            END IF;
            o_already_processed := true;
            RETURN;
        END IF;
        IF NOT v_expense.box_is_active THEN
            RAISE EXCEPTION 'لا يمكن الإلغاء: الصندوق الذي دفع المبلغ لم يعد نشطاً.'
                USING ERRCODE = 'FX409';
        END IF;

        INSERT INTO public.journal_entries
            (entry_number, branch_id, created_by, description, entry_status)
        VALUES ('CBX-' || upper(replace(v_key::text, '-', '')), v_branch, p_actor_id,
                'Voids expense entry ' || p_entry_id, 'draft')
        RETURNING entry_id INTO v_entry;
        INSERT INTO public.journal_entry_lines
            (entry_id, account_id, currency_id, debit, credit, exchange_rate,
             description, debit_usd, credit_usd)
        SELECT v_entry, l.account_id, l.currency_id, l.credit, l.debit, l.exchange_rate,
               l.description, l.credit_usd, l.debit_usd
        FROM public.journal_entry_lines l WHERE l.entry_id = p_entry_id ORDER BY l.line_id;

        v_movement := public.record_cashbox_movement(
            v_expense.cashbox_id::integer, p_actor_id, 'deposit', v_expense.amount, NULL,
            v_key, 'إلغاء السند ' || p_entry_id);
        INSERT INTO public.cashbox_journal_links (cashbox_transaction_id, journal_entry_id)
        VALUES (v_movement, v_entry);
        UPDATE public.journal_entries SET entry_status = 'posted' WHERE entry_id = v_entry;

        UPDATE public.expenses
        SET void_entry_id = v_entry, voided_by = p_actor_id, voided_at = now(),
            void_reason = btrim(p_reason)
        WHERE expense_id = v_expense.expense_id;
        o_already_processed := false;
    END;
    $function$
"""

# (old, new) in the list of b8e3f1a6c924
LIST_CHANGES = (
    ("performed_by text)", "performed_by text, void_reason text, voids_entry_id bigint)"),
    ("SELECT j.entry_id, j.entry_date, j.transaction_id,\n                   CASE ",
     "SELECT j.entry_id, j.entry_date, j.transaction_id,\n"
     "                   x.void_reason, y.journal_entry_id AS voids_entry_id,\n"
     "                   CASE WHEN y.expense_id IS NOT NULL THEN 'expense_void'\n"
     "                        "),
    ("c.category_name, x.description\n",
     "c.category_name, coalesce(x.description, y.void_reason) AS description\n"),
    ("LEFT JOIN public.expense_categories c ON c.category_code = x.category_code",
     "LEFT JOIN public.expenses y ON y.void_entry_id = j.entry_id\n"
     "            LEFT JOIN public.expense_categories c\n"
     "              ON c.category_code = coalesce(x.category_code, y.category_code)"),
    ("t.user_id = p_actor_id))",
     "t.user_id = p_actor_id\n                         OR y.created_by = p_actor_id))"),
    ("tx.transfer_reference::text, m.performed_by\n",
     "tx.transfer_reference::text, m.performed_by, v.void_reason, v.voids_entry_id\n"),
)

SIGNATURE = "public.finex_api_void_expense(integer, bigint, text)"


def _previous():
    path = Path(__file__).with_name("b8e3f1a6c924_expenses_and_taxes.py")
    spec = importlib.util.spec_from_file_location("finex_b8e3f1a6c924", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _set_list(new: bool) -> None:
    previous = _previous()
    function, signature = previous.LIST, previous.SIGNATURES[1]
    if new:
        for old, changed in LIST_CHANGES:
            if function.count(old) != 1:
                raise RuntimeError(f"b8e3f1a6c924 has another list than expected: {old}")
            function = function.replace(old, changed)
    # Its columns change, so it cannot be replaced in place.
    op.execute(f"DROP FUNCTION {signature}")
    op.execute(function)
    op.execute(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {signature} TO finex_app")


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    op.execute("""
        ALTER TABLE public.expenses
            ADD COLUMN void_entry_id bigint
                CONSTRAINT expenses_void_entry_key UNIQUE
                CONSTRAINT expenses_void_entry_fkey REFERENCES public.journal_entries,
            ADD COLUMN voided_by integer
                CONSTRAINT expenses_voided_by_fkey REFERENCES public.users,
            ADD COLUMN voided_at timestamptz,
            ADD COLUMN void_reason text,
            ADD CONSTRAINT chk_expense_void CHECK (
                num_nulls(void_entry_id, voided_by, voided_at, void_reason) IN (0, 4))
    """)
    op.execute(VOID)
    op.execute(f"REVOKE ALL ON FUNCTION {SIGNATURE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {SIGNATURE} TO finex_app")
    _set_list(new=True)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    op.execute("""
        DO $do$ BEGIN
            IF EXISTS (SELECT 1 FROM public.expenses WHERE void_entry_id IS NOT NULL) THEN
                RAISE EXCEPTION 'downgrade refused: there are voided expenses';
            END IF;
        END $do$
    """)
    op.execute(f"DROP FUNCTION {SIGNATURE}")
    _set_list(new=False)
    op.execute("""
        ALTER TABLE public.expenses
            DROP COLUMN void_entry_id, DROP COLUMN voided_by, DROP COLUMN voided_at,
            DROP COLUMN void_reason
    """)
