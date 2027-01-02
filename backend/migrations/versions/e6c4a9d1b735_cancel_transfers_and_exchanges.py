"""Transfers and exchanges can be cancelled, without deleting anything

finex_api_cancel_transfer() closes a transfer that was not paid out.
- Before its money was collected nothing was posted, so nothing moves. Whoever issued it may
  do that, and a manager of the sending branch. While it waits for the approval of a manager,
  the manager rejects it instead.
- After that only a manager may. The amount and the fee leave the cashbox that received them,
  to be handed back to the sender.
- Once it was paid out nobody may: the money is with the beneficiary.

finex_api_cancel_exchange() takes a completed exchange back, by a manager and on its own day
in Hebron only: later the old rate would be a free choice between two prices.

Both need a reason. What was posted stays; a second entry is the exact opposite, at the
original rates and USD amounts, so that profit and balances are as before. The entry has no
transaction_id, like the voiding of an expense: a transaction has one deposit and one
withdrawal at most. transaction_cancellations says which transaction it belongs to, and
enforce_cashbox_owner() lets a manager withdraw from the cashbox of an employee for it only.

The same row lock on the transaction is taken by the collection and the payout, so that a
transfer is either paid or cancelled. The employee gets a notification (type
operation_cancelled) that names amounts, but no person.

An employee who cancels the own transfer before its approval closes the request, too, and is
not told that a manager rejected it.

Downgrade refuses while there are cancellations, and deletes the notifications.

Revision ID: e6c4a9d1b735
Revises: d3f9b7e5a128
Create Date: 2027-01-02
"""
import importlib.util
from pathlib import Path
from typing import Sequence, Union

from alembic import op


revision: str = "e6c4a9d1b735"
down_revision: Union[str, Sequence[str], None] = "d3f9b7e5a128"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


NEW_TYPE = "operation_cancelled"

TABLE = """
    CREATE TABLE public.transaction_cancellations (
        transaction_id integer PRIMARY KEY REFERENCES public.transactions,
        cancelled_by integer NOT NULL REFERENCES public.users,
        cancelled_at timestamptz NOT NULL DEFAULT now(),
        reason text NOT NULL CHECK (length(reason) BETWEEN 5 AND 500),
        -- Null if no money had moved.
        entry_id bigint UNIQUE REFERENCES public.journal_entries,
        void_entry_id bigint UNIQUE REFERENCES public.journal_entries,
        -- What leaves a cashbox again; enforce_cashbox_owner() looks for it.
        cashbox_id integer REFERENCES public.cashboxes,
        amount numeric(18, 2) CHECK (amount > 0),
        void_key uuid UNIQUE,
        CHECK (num_nonnulls(entry_id, void_entry_id, cashbox_id, amount, void_key) IN (0, 5))
    )
"""

# What both functions check first. Returns true for a repeated request.
CHECK = """
    CREATE FUNCTION finex_private.is_cancelled(
        p_transaction_id integer, p_status text, p_actor_id integer, p_reason text)
    RETURNS boolean
    LANGUAGE plpgsql STABLE SET search_path = pg_catalog, public, pg_temp
    AS $function$
    BEGIN
        IF p_status <> 'cancelled' THEN
            RETURN false;
        END IF;
        PERFORM 1 FROM public.transaction_cancellations c
        WHERE c.transaction_id = p_transaction_id AND c.cancelled_by = p_actor_id
          AND c.reason = p_reason;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'أُلغيت هذه العملية من قبل.' USING ERRCODE = 'FX409';
        END IF;
        RETURN true;
    END;
    $function$
"""

REVERSE = """
    CREATE FUNCTION finex_private.reverse_transaction_entry(
        p_transaction_id integer, p_entry_id bigint, p_actor_id integer, p_reason text)
    RETURNS void
    LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp
    AS $function$
    DECLARE
        v_branch integer;
        v_received record;
        v_movement record;
        v_entry bigint;
        v_key uuid := gen_random_uuid();
        v_movement_key uuid;
    BEGIN
        SELECT j.branch_id INTO STRICT v_branch FROM public.journal_entries j
        WHERE j.entry_id = p_entry_id AND j.entry_status = 'posted';
        -- In the order in which every other operation locks them.
        PERFORM 1 FROM public.cashboxes b
        WHERE b.cashbox_id IN (
            SELECT t.cashbox_id FROM public.cashbox_journal_links k
            JOIN public.cashbox_transactions t USING (cashbox_transaction_id)
            WHERE k.journal_entry_id = p_entry_id)
        ORDER BY b.cashbox_id FOR UPDATE;
        PERFORM 1 FROM public.cashbox_journal_links k
        JOIN public.cashbox_transactions t USING (cashbox_transaction_id)
        JOIN public.cashboxes b ON b.cashbox_id = t.cashbox_id
        WHERE k.journal_entry_id = p_entry_id AND NOT b.is_active;
        IF FOUND THEN
            RAISE EXCEPTION 'لا يمكن الإلغاء: الصندوق الذي سُجلت فيه العملية لم يعد نشطاً.'
                USING ERRCODE = 'FX409';
        END IF;
        PERFORM 1 FROM public.journal_entry_lines l
        WHERE l.entry_id = p_entry_id
          AND NOT public.has_accounting_valuation(l.currency_id::integer, v_branch);
        IF FOUND THEN
            RAISE EXCEPTION 'لا يمكن الإلغاء: لا يوجد سعر تقييم محاسبي سارٍ في الفرع لعملة العملية.'
                USING ERRCODE = 'FX409';
        END IF;
        -- Each of these entries received money once.
        SELECT t.cashbox_id, t.amount, b.balance, c.currency_code INTO STRICT v_received
        FROM public.cashbox_journal_links k
        JOIN public.cashbox_transactions t USING (cashbox_transaction_id)
        JOIN public.cashboxes b ON b.cashbox_id = t.cashbox_id
        JOIN public.currencies c ON c.currency_id = b.currency_id
        WHERE k.journal_entry_id = p_entry_id AND t.transaction_type = 'deposit';
        IF v_received.balance < v_received.amount THEN
            RAISE EXCEPTION 'لا يمكن الإلغاء: يجب إخراج % % من الصندوق، ورصيده الآن %.',
                v_received.amount, v_received.currency_code, v_received.balance
                USING ERRCODE = 'FX409';
        END IF;

        INSERT INTO public.journal_entries
            (entry_number, branch_id, created_by, description, entry_status)
        VALUES ('CBX-' || upper(replace(v_key::text, '-', '')), v_branch, p_actor_id,
                'Cancels transaction ' || p_transaction_id, 'draft')
        RETURNING entry_id INTO v_entry;
        INSERT INTO public.journal_entry_lines
            (entry_id, account_id, currency_id, debit, credit, exchange_rate,
             description, debit_usd, credit_usd)
        SELECT v_entry, l.account_id, l.currency_id, l.credit, l.debit, l.exchange_rate,
               l.description, l.credit_usd, l.debit_usd
        FROM public.journal_entry_lines l WHERE l.entry_id = p_entry_id ORDER BY l.line_id;
        -- Before the withdrawal: enforce_cashbox_owner() looks for it.
        INSERT INTO public.transaction_cancellations
            (transaction_id, cancelled_by, reason, entry_id, void_entry_id, cashbox_id,
             amount, void_key)
        VALUES (p_transaction_id, p_actor_id, p_reason, p_entry_id, v_entry,
                v_received.cashbox_id, v_received.amount, v_key);
        FOR v_movement IN
            SELECT t.cashbox_id, t.amount, t.transaction_type = 'deposit' AS was_deposit
            FROM public.cashbox_journal_links k
            JOIN public.cashbox_transactions t USING (cashbox_transaction_id)
            WHERE k.journal_entry_id = p_entry_id ORDER BY t.cashbox_id
        LOOP
            v_movement_key := CASE WHEN v_movement.was_deposit THEN v_key
                                   ELSE gen_random_uuid() END;
            INSERT INTO public.cashbox_journal_links (cashbox_transaction_id, journal_entry_id)
            VALUES (public.record_cashbox_movement(
                        v_movement.cashbox_id, p_actor_id,
                        CASE WHEN v_movement.was_deposit THEN 'withdrawal' ELSE 'deposit' END,
                        v_movement.amount, NULL, v_movement_key,
                        'إلغاء العملية ' || p_transaction_id),
                    v_entry);
        END LOOP;
        UPDATE public.journal_entries SET entry_status = 'posted' WHERE entry_id = v_entry;
    END;
    $function$
"""

CANCEL_TRANSFER = f"""
    CREATE FUNCTION public.finex_api_cancel_transfer(
        p_actor_id integer, p_transaction_id integer, p_reason text,
        OUT o_already_processed boolean)
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
    AS $function$
    DECLARE
        v_actor public.users;
        v_manager boolean;
        t public.transactions;
        v_fee numeric;
        v_payout text;
        v_entry bigint;
        v_currency text;
        v_reason text := btrim(p_reason);
    BEGIN
        PERFORM finex_private.require_actor(p_actor_id, 'can_issue_transfers');
        IF v_reason IS NULL OR length(v_reason) NOT BETWEEN 5 AND 500 THEN
            RAISE EXCEPTION 'سبب الإلغاء مطلوب، من 5 إلى 500 حرف.' USING ERRCODE = 'FX400';
        END IF;
        SELECT * INTO v_actor FROM public.users WHERE user_id = p_actor_id;
        v_manager := v_actor.role = 'manager';
        -- The collection and the payout wait here, or this waits for them.
        SELECT x.* INTO t FROM public.transactions x
        WHERE x.transaction_id = p_transaction_id AND x.branch_id = v_actor.branch_id
          AND x.transaction_type = 'outgoing_transfer' FOR UPDATE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'الحوالة غير موجودة في فرعك.' USING ERRCODE = 'FX404';
        END IF;
        IF NOT v_manager AND t.user_id <> p_actor_id THEN
            RAISE EXCEPTION 'يلغي الحوالة من أصدرها أو مدير الفرع.' USING ERRCODE = 'FX403';
        END IF;
        o_already_processed := finex_private.is_cancelled(
            p_transaction_id, t.transaction_status, p_actor_id, v_reason);
        IF o_already_processed THEN
            RETURN;
        END IF;
        SELECT d.fee_amount, d.payout_status INTO STRICT v_fee, v_payout
        FROM public.transfer_details d WHERE d.transaction_id = p_transaction_id FOR UPDATE;
        IF v_payout = 'paid' THEN
            RAISE EXCEPTION 'صُرفت الحوالة للمستفيد، فلا يمكن إلغاؤها.' USING ERRCODE = 'FX409';
        END IF;

        IF t.transaction_status = 'pending' THEN
            IF t.user_id <> p_actor_id AND EXISTS (
                SELECT 1 FROM public.approvals a
                WHERE a.transaction_id = p_transaction_id AND a.approval_status = 'pending') THEN
                RAISE EXCEPTION 'الحوالة بانتظار موافقتك. ارفضها من موافقات إصدار الحوالات.'
                    USING ERRCODE = 'FX409';
            END IF;
            UPDATE public.approvals
            SET approval_status = 'rejected', reviewed_by = p_actor_id,
                reviewed_at = clock_timestamp(), review_notes = v_reason
            WHERE transaction_id = p_transaction_id AND approval_status = 'pending';
            INSERT INTO public.transaction_cancellations (transaction_id, cancelled_by, reason)
            VALUES (p_transaction_id, p_actor_id, v_reason);
        ELSIF t.transaction_status = 'approved' THEN
            IF NOT v_manager THEN
                RAISE EXCEPTION 'حُصّل مبلغ الحوالة، فلا يلغيها إلا مدير الفرع.'
                    USING ERRCODE = 'FX403';
            END IF;
            SELECT j.entry_id INTO STRICT v_entry FROM public.journal_entries j
            WHERE j.entry_number = 'FINEX-TRANSFER-COLLECT-' || p_transaction_id;
            PERFORM finex_private.reverse_transaction_entry(
                p_transaction_id, v_entry, p_actor_id, v_reason);
        ELSE
            RAISE EXCEPTION 'لا يمكن إلغاء الحوالة في حالتها الحالية.' USING ERRCODE = 'FX409';
        END IF;
        UPDATE public.transactions SET transaction_status = 'cancelled'
        WHERE transaction_id = p_transaction_id;
        UPDATE public.transfer_details SET payout_status = 'cancelled'
        WHERE transaction_id = p_transaction_id;

        SELECT c.currency_code INTO STRICT v_currency FROM public.currencies c
        WHERE c.currency_id = t.from_currency_id;
        -- Who issued it, and whose cashbox the money left.
        INSERT INTO public.notifications
            (user_id, branch_id, for_managers, notification_type, event_key, title, message,
             action_type, action_id, created_at)
        SELECT u.user_id, u.branch_id, false, '{NEW_TYPE}', 'cancelled:' || p_transaction_id,
               'أُلغيت حوالة',
               format('ألغى مدير الفرع حوالة بمبلغ %s %s', x.amount, v_currency)
               || CASE WHEN v_entry IS NULL THEN ' قبل تحصيلها.'
                       WHEN u.user_id = b.user_id
                       THEN format('. خرج من صندوقك %s %s مع العمولة، ويُعاد المبلغ إلى المرسل.',
                                   x.total, v_currency)
                       ELSE '. يُعاد المبلغ مع العمولة إلى المرسل.' END,
               'transfer_alert', p_transaction_id, clock_timestamp()
        FROM (SELECT to_char(t.amount, 'FM999,999,999,999,999,990.00') AS amount,
                     to_char(t.amount + v_fee, 'FM999,999,999,999,999,990.00') AS total) x
        LEFT JOIN public.transaction_cancellations k ON k.transaction_id = p_transaction_id
        LEFT JOIN public.cashboxes b ON b.cashbox_id = k.cashbox_id
        JOIN public.users u ON u.user_id IN (t.user_id, b.user_id)
        WHERE u.is_active AND u.branch_id = t.branch_id AND u.user_id <> p_actor_id
        ON CONFLICT (user_id, event_key) DO NOTHING;
    END;
    $function$
"""

CANCEL_EXCHANGE = f"""
    CREATE FUNCTION public.finex_api_cancel_exchange(
        p_actor_id integer, p_transaction_id integer, p_reason text,
        OUT o_already_processed boolean)
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
    AS $function$
    DECLARE
        v_branch integer;
        t public.transactions;
        v_entry record;
        v_reason text := btrim(p_reason);
    BEGIN
        PERFORM finex_private.require_actor(p_actor_id, NULL);
        SELECT u.branch_id INTO v_branch FROM public.users u
        WHERE u.user_id = p_actor_id AND u.role = 'manager';
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Only a manager cancels exchanges' USING ERRCODE = '42501';
        END IF;
        IF v_reason IS NULL OR length(v_reason) NOT BETWEEN 5 AND 500 THEN
            RAISE EXCEPTION 'سبب الإلغاء مطلوب، من 5 إلى 500 حرف.' USING ERRCODE = 'FX400';
        END IF;
        SELECT x.* INTO t FROM public.transactions x
        WHERE x.transaction_id = p_transaction_id AND x.branch_id = v_branch
          AND x.transaction_type = 'exchange' FOR UPDATE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'عملية الصرافة غير موجودة في فرعك.' USING ERRCODE = 'FX404';
        END IF;
        o_already_processed := finex_private.is_cancelled(
            p_transaction_id, t.transaction_status, p_actor_id, v_reason);
        IF o_already_processed THEN
            RETURN;
        END IF;
        IF t.transaction_status <> 'completed' THEN
            RAISE EXCEPTION 'لم تُنفّذ هذه العملية، فلا يوجد ما يُلغى.' USING ERRCODE = 'FX409';
        END IF;
        SELECT j.entry_id, j.entry_date INTO STRICT v_entry FROM public.journal_entries j
        WHERE j.entry_number = 'FINEX-TX-' || p_transaction_id;
        IF (v_entry.entry_date AT TIME ZONE 'Asia/Hebron')::date
           <> (now() AT TIME ZONE 'Asia/Hebron')::date THEN
            RAISE EXCEPTION 'تُلغى عملية الصرافة في يوم تنفيذها فقط. سجّل عملية معاكسة بالسعر الحالي.'
                USING ERRCODE = 'FX409';
        END IF;
        PERFORM finex_private.reverse_transaction_entry(
            p_transaction_id, v_entry.entry_id, p_actor_id, v_reason);
        UPDATE public.transactions SET transaction_status = 'cancelled'
        WHERE transaction_id = p_transaction_id;

        INSERT INTO public.notifications
            (user_id, branch_id, for_managers, notification_type, event_key, title, message,
             action_type, action_id, created_at)
        SELECT u.user_id, u.branch_id, false, '{NEW_TYPE}', 'cancelled:' || p_transaction_id,
               'أُلغيت عملية صرافة',
               format('ألغى مدير الفرع عملية صرافة: عاد إلى صندوقك %s %s، وخرج منه %s %s.',
                      to_char(t.amount, 'FM999,999,999,999,999,990.00'), paid.currency_code,
                      to_char(t.converted_amount, 'FM999,999,999,999,999,990.00'),
                      received.currency_code),
               'exchange', p_transaction_id, clock_timestamp()
        FROM public.users u, public.currencies paid, public.currencies received
        WHERE u.user_id = t.user_id AND u.is_active AND u.branch_id = t.branch_id
          AND u.user_id <> p_actor_id
          AND paid.currency_id = t.from_currency_id
          AND received.currency_id = t.to_currency_id
        ON CONFLICT (user_id, event_key) DO NOTHING;
    END;
    $function$
"""

API_FUNCTIONS = (
    "finex_api_cancel_transfer(integer, integer, text)",
    "finex_api_cancel_exchange(integer, integer, text)",
)

# {function: ((text before, text after), ...)}: each text occurs exactly once.
EDITS = {
    "enforce_cashbox_owner": (
        ("            RAISE EXCEPTION 'Cashbox does not belong to the employee'",
         """            -- What a cancelled transfer or exchange had brought in.
            IF NEW.transaction_id IS NULL AND NEW.transaction_type = 'withdrawal'
               AND EXISTS (SELECT 1 FROM public.transaction_cancellations
                           WHERE cashbox_id = NEW.cashbox_id AND amount = NEW.amount
                             AND void_key = NEW.idempotency_key
                             AND cancelled_by = NEW.user_id) THEN
                RETURN NEW;
            END IF;

            RAISE EXCEPTION 'Cashbox does not belong to the employee'"""),
    ),
    "finex_api_list_vouchers": (
        ("SELECT j.entry_id, j.entry_date, j.transaction_id,",
         "SELECT j.entry_id, j.entry_date,\n"
         "                   coalesce(j.transaction_id, nw.transaction_id) AS transaction_id,"),
        ("                            kv.void_reason) AS void_reason",
         "                            kv.void_reason, nv.reason) AS void_reason"),
        ("                            kw.entry_id) AS voids_entry_id",
         "                            kw.entry_id, nw.entry_id) AS voids_entry_id"),
        ("                        WHEN kw.entry_id IS NOT NULL THEN 'capital_void'",
         "                        WHEN kw.entry_id IS NOT NULL THEN 'capital_void'\n"
         "                        WHEN nw.entry_id IS NOT NULL\n"
         "                        THEN CASE WHEN nt.transaction_type = 'exchange'\n"
         "                                  THEN 'exchange_cancel' ELSE 'transfer_cancel' END"),
        ("coalesce(x.description, y.void_reason, kw.void_reason)",
         "coalesce(x.description, y.void_reason, kw.void_reason, nw.reason)"),
        ("            LEFT JOIN public.capital_voids kw ON kw.void_entry_id = j.entry_id",
         "            LEFT JOIN public.capital_voids kw ON kw.void_entry_id = j.entry_id\n"
         "            LEFT JOIN public.transaction_cancellations nv ON nv.entry_id = j.entry_id\n"
         "            LEFT JOIN public.transaction_cancellations nw\n"
         "              ON nw.void_entry_id = j.entry_id\n"
         "            LEFT JOIN public.transactions nt ON nt.transaction_id = nw.transaction_id"),
        ("OR cl.user_id = p_actor_id)",
         "OR cl.user_id = p_actor_id\n"
         "                             OR nw.entry_id IS NOT NULL AND EXISTS (\n"
         "                                 SELECT 1 FROM public.cashboxes nb\n"
         "                                 WHERE nb.cashbox_id = t.cashbox_id\n"
         "                                   AND nb.user_id = p_actor_id))"),
    ),
}

# Nobody is told about the own decision.
NOTIFY = "finex_private.notify_transfer_approval()"
NOTIFY_OLD = "        IF NOT FOUND THEN    -- an exchange\n"
NOTIFY_NEW = ("        IF NOT FOUND    -- an exchange\n"
              "           OR NOT v_request AND NEW.reviewed_by = NEW.requested_by THEN\n")


def _earlier(name: str):
    path = next(Path(__file__).parent.glob(f"{name}_*.py"))
    spec = importlib.util.spec_from_file_location(f"finex_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _edit_functions(reverse: bool) -> None:
    """CREATE OR REPLACE keeps the owner, the grants and SECURITY DEFINER."""
    helpers = _earlier("c5e1f8a2d394")
    for function, edits in EDITS.items():
        definition = helpers._definition(function)
        for old, new in (reversed(edits) if reverse else edits):
            definition = helpers._swap(
                definition, *((new, old) if reverse else (old, new)), function)
        helpers._run(definition)
    definition = op.get_bind().exec_driver_sql(
        f"SELECT pg_get_functiondef('{NOTIFY}'::regprocedure)").scalar_one()
    texts = (NOTIFY_NEW, NOTIFY_OLD) if reverse else (NOTIFY_OLD, NOTIFY_NEW)
    helpers._run(helpers._swap(definition, *texts, NOTIFY))


def _set_types(*added: str) -> None:
    unusual = _earlier("b9d5f7a3e821")
    unusual._set_types(unusual.NEW_TYPE, *added)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    _set_types(NEW_TYPE)
    op.execute(TABLE)
    for statement in (CHECK, REVERSE, CANCEL_TRANSFER, CANCEL_EXCHANGE):
        # No driver parameters here, so that % stays as it is.
        op.get_bind().exec_driver_sql(statement.replace("%", "%%"))
    _edit_functions(reverse=False)
    op.execute("REVOKE ALL ON public.transaction_cancellations FROM PUBLIC, finex_app")
    op.execute("GRANT SELECT ON public.transaction_cancellations TO finex_app")
    op.execute("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA finex_private FROM PUBLIC")
    for function in API_FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION public.{function} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{function} TO finex_app")


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    op.execute("""
        DO $do$ BEGIN
            IF EXISTS (SELECT 1 FROM public.transaction_cancellations) THEN
                RAISE EXCEPTION 'downgrade refused: there are cancelled transactions';
            END IF;
        END $do$
    """)
    _edit_functions(reverse=True)
    for function in API_FUNCTIONS:
        op.execute(f"DROP FUNCTION public.{function}")
    op.execute("DROP FUNCTION finex_private.reverse_transaction_entry("
               "integer, bigint, integer, text)")
    op.execute("DROP FUNCTION finex_private.is_cancelled(integer, text, integer, text)")
    op.execute("DROP TABLE public.transaction_cancellations")
    op.execute(f"DELETE FROM public.notifications WHERE notification_type = '{NEW_TYPE}'")
    _set_types()
