"""Closing a cashbox at the end of a shift

An employee counts the cash of the own cashbox in every currency.
finex_api_close_cashbox() compares it with the balances. If all agree, the cashbox is closed.
Otherwise the closing waits for a manager of the branch, who accepts the differences, which
posts them, or rejects the closing, so that the employee counts again. A manager's own
closing is not asked about.

A shortage is debited to the new account 5800, an overage credited to the new account 4300;
one entry has all currencies of a closing. Whether an employee owes a shortage is not decided
here.

While a closing waits, and after it until finex_api_open_shift(), the trigger
trg_require_open_cashbox refuses every movement of the cashbox, whoever makes it. A cashbox
that was never closed is open, so nothing changes until somebody closes one.

Every closing keeps what its shift began with, took in and paid out. A shift is the movements
after last_movement_id of the closing before it: their numbers are given under the lock of the
cashbox, their times are not.

The API account has no right on the tables; the functions take the actor from
finex_verified_actor().

Downgrade is refused while a closing waits. It drops the closings, so that every cashbox is
open; posted differences stay, and with them their accounts.

Revision ID: f3b6d8a1c470
Revises: e1a7c4d9b352
Create Date: 2027-01-01
"""
import importlib.util
from pathlib import Path
from typing import Sequence, Union

from alembic import op


revision: str = "f3b6d8a1c470"
down_revision: Union[str, Sequence[str], None] = "e1a7c4d9b352"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


NEW_TYPES = ("closing_request", "closing_decision")

# %s is the list of the differences.
NEW_TEXTS = """            ('closing_requested', 'إغلاق صندوق بفرق يحتاج موافقتك',
             'هناك طلب إغلاق صندوق بفرق: %s. افتح إغلاقات الصناديق للمراجعة.'),
            ('closing_approved', 'أُغلق صندوقك',
             'وافق مدير الفرع على إغلاق صندوقك بفرق: %s.'),
            ('closing_rejected', 'رُفض إغلاق صندوقك',
             'رفض مدير الفرع إغلاق صندوقك بفرق: %s. راجع السبب وأعد العد.'),
"""

API_FUNCTIONS = (
    "finex_api_cashbox_shift()",
    "finex_api_close_cashbox(jsonb, text)",
    "finex_api_decide_cashbox_closing(integer, boolean, text)",
    "finex_api_cancel_cashbox_closing(integer)",
    "finex_api_open_shift(integer)",
    "finex_api_list_cashbox_closings(integer, text, integer, integer)",
)

ACTIVE = "(status = 'pending' OR status = 'closed' AND reopened_at IS NULL)"

TABLES = ("""
    CREATE TABLE public.cashbox_closings (
        closing_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        branch_id integer NOT NULL REFERENCES public.branches (branch_id),
        user_id integer NOT NULL REFERENCES public.users (user_id),
        status varchar(10) NOT NULL DEFAULT 'pending'
            CHECK (status IN ('pending', 'closed', 'rejected', 'cancelled')),
        opened_at timestamptz,
        created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        notes varchar(500),
        decided_by integer REFERENCES public.users (user_id),
        decided_at timestamptz,
        decision_reason varchar(500),
        entry_key uuid NOT NULL UNIQUE DEFAULT gen_random_uuid(),
        entry_id bigint UNIQUE REFERENCES public.journal_entries (entry_id),
        reopened_at timestamptz,
        last_movement_id integer,
        CONSTRAINT chk_cashbox_closing_decision CHECK (
            num_nonnulls(decided_by, decided_at) = CASE status WHEN 'pending' THEN 0 ELSE 2 END
            AND (status <> 'rejected' OR decision_reason IS NOT NULL)
            AND (entry_id IS NULL OR status = 'closed')
            AND (reopened_at IS NULL OR status = 'closed'))
    )
""", """
    CREATE TABLE public.cashbox_closing_lines (
        closing_id integer NOT NULL REFERENCES public.cashbox_closings (closing_id),
        cashbox_id integer NOT NULL REFERENCES public.cashboxes (cashbox_id),
        currency_id integer NOT NULL REFERENCES public.currencies (currency_id),
        opening_balance numeric(18,2) NOT NULL,
        total_in numeric(18,2) NOT NULL,
        total_out numeric(18,2) NOT NULL,
        expected numeric(18,2) NOT NULL,
        counted numeric(18,2) NOT NULL CHECK (counted >= 0),
        movement_key uuid NOT NULL UNIQUE DEFAULT gen_random_uuid(),
        PRIMARY KEY (closing_id, cashbox_id)
    )
""")

SHIFT = """
    CREATE FUNCTION finex_private.cashbox_shift(p_user integer) RETURNS TABLE (
        cashbox_id integer, currency_id integer, opening_balance numeric, total_in numeric,
        total_out numeric, balance numeric
    )
    LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp
    AS $function$
        SELECT b.cashbox_id, b.currency_id, b.balance - s.total_in + s.total_out,
               s.total_in, s.total_out, b.balance
        FROM public.cashboxes b
        JOIN public.users u ON u.user_id = b.user_id AND u.branch_id = b.branch_id
        CROSS JOIN LATERAL (
            SELECT coalesce(sum(t.amount) FILTER (WHERE t.transaction_type = 'deposit'), 0.00)
                       AS total_in,
                   coalesce(sum(t.amount) FILTER (WHERE t.transaction_type = 'withdrawal'),
                            0.00) AS total_out
            FROM public.cashbox_transactions t
            WHERE t.cashbox_id = b.cashbox_id AND t.cashbox_transaction_id > coalesce((
                SELECT max(c.last_movement_id) FROM public.cashbox_closings c
                WHERE c.user_id = p_user AND c.reopened_at IS NOT NULL), 0)
        ) s
        WHERE b.user_id = p_user AND b.is_active
    $function$
"""

REQUIRE_OPEN = """
    CREATE FUNCTION finex_private.require_open_cashbox() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    BEGIN
        -- Waits for a closing that is being made; the next statement sees it.
        PERFORM 1 FROM public.cashboxes WHERE cashbox_id = NEW.cashbox_id FOR UPDATE;
        IF EXISTS (
            SELECT 1 FROM public.cashbox_closing_lines l
            JOIN public.cashbox_closings c USING (closing_id)
            WHERE l.cashbox_id = NEW.cashbox_id
              AND (c.status = 'pending' OR c.status = 'closed' AND c.reopened_at IS NULL)
              AND l.movement_key IS DISTINCT FROM NEW.idempotency_key    -- its difference
        ) THEN
            RAISE EXCEPTION 'الصندوق مغلق بعد نهاية الوردية. يجب أن يفتح صاحبه وردية جديدة أولاً.' USING ERRCODE = 'FX409';
        END IF;
        RETURN NEW;
    END;
    $function$
"""

DIFFERENCES = """
    CREATE FUNCTION finex_private.closing_differences(p_closing_id integer) RETURNS text
    LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp
    AS $function$
        SELECT string_agg(
            CASE WHEN l.counted < l.expected THEN 'عجز ' ELSE 'زيادة ' END
            || to_char(abs(l.counted - l.expected), 'FM999,999,999,999,999,990.00') || ' '
            || c.currency_code, '، ' ORDER BY c.exchange_priority, c.currency_id)
        FROM public.cashbox_closing_lines l JOIN public.currencies c USING (currency_id)
        WHERE l.closing_id = p_closing_id AND l.counted <> l.expected
    $function$
"""

NOTIFY = """
    CREATE FUNCTION finex_private.notify_cashbox_closing(
        p_closing_id integer, p_branch integer, p_text text, p_users integer[]
    ) RETURNS void
    LANGUAGE sql SET search_path = pg_catalog, pg_temp
    AS $function$
        INSERT INTO public.notifications
            (user_id, branch_id, for_managers, notification_type, event_key, title, message,
             action_type, action_id, created_at)
        SELECT u.user_id, u.branch_id, p_text = 'closing_requested',
               CASE WHEN p_text = 'closing_requested' THEN 'closing_request'
                    ELSE 'closing_decision' END,
               format('%s:%s', p_text, p_closing_id), x.title,
               format(x.message, finex_private.closing_differences(p_closing_id)),
               'cashbox_closing', p_closing_id, clock_timestamp()
        FROM public.users u, finex_private.notification_text(p_text) x
        WHERE u.user_id = ANY (p_users) AND u.is_active AND u.branch_id = p_branch
        ORDER BY u.user_id
        ON CONFLICT (user_id, event_key) DO NOTHING
    $function$
"""

FINISH = """
    CREATE FUNCTION finex_private.finish_cashbox_closing(
        p_closing_id integer, p_actor integer, p_reason text
    ) RETURNS void
    -- validate_journal_posting() finds its tables only with public in the path.
    LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp
    AS $function$
    DECLARE
        c public.cashbox_closings;
        l record;
        v_cash bigint;
        v_other bigint;
        v_rate numeric;
        v_size numeric;
        v_usd numeric(20, 4);
        v_entry bigint;
        v_movement integer;
    BEGIN
        SELECT * INTO STRICT c FROM public.cashbox_closings
        WHERE closing_id = p_closing_id AND status = 'pending' FOR UPDATE;
        PERFORM 1 FROM public.cashboxes WHERE cashbox_id IN (
            SELECT cashbox_id FROM public.cashbox_closing_lines
            WHERE closing_id = p_closing_id)
        ORDER BY cashbox_id FOR UPDATE;
        IF EXISTS (SELECT 1 FROM public.cashbox_closing_lines x
                   JOIN public.cashboxes b USING (cashbox_id)
                   WHERE x.closing_id = p_closing_id
                     AND (NOT b.is_active OR b.balance <> x.expected)) THEN
            RAISE EXCEPTION 'تغيّر صندوق الموظف بعد العد. ارفض الإغلاق ليعيد العد.'
                USING ERRCODE = 'FX409';
        END IF;

        IF EXISTS (SELECT 1 FROM public.cashbox_closing_lines
                   WHERE closing_id = p_closing_id AND counted <> expected) THEN
            INSERT INTO public.journal_entries
                (entry_number, branch_id, created_by, description, entry_status)
            VALUES ('CBX-' || upper(replace(c.entry_key::text, '-', '')), c.branch_id, p_actor,
                    'Differences of cashbox closing ' || p_closing_id, 'draft')
            RETURNING entry_id INTO v_entry;
        END IF;
        -- Before the movements: enforce_cashbox_owner() looks for the closed one.
        UPDATE public.cashbox_closings
        SET status = 'closed', decided_by = p_actor, decided_at = clock_timestamp(),
            decision_reason = p_reason, entry_id = v_entry
        WHERE closing_id = p_closing_id;
        IF v_entry IS NULL THEN
            RETURN;
        END IF;

        SELECT account_id INTO STRICT v_cash FROM public.accounts
        WHERE account_code = '1100' AND is_active;
        FOR l IN
            SELECT x.*, cur.currency_code, x.counted > x.expected AS is_over
            FROM public.cashbox_closing_lines x JOIN public.currencies cur USING (currency_id)
            WHERE x.closing_id = p_closing_id AND x.counted <> x.expected
            ORDER BY x.cashbox_id
        LOOP
            v_size := abs(l.counted - l.expected);
            SELECT account_id INTO STRICT v_other FROM public.accounts
            WHERE account_code = CASE WHEN l.is_over THEN '4300' ELSE '5800' END AND is_active;
            BEGIN
                v_rate := public.get_accounting_usd_rate(
                    l.currency_id, c.branch_id, CURRENT_TIMESTAMP);
            EXCEPTION WHEN raise_exception THEN
                RAISE EXCEPTION 'لا يوجد سعر تقييم رسمي سارٍ لعملة % في فرعك.', l.currency_code
                    USING ERRCODE = 'FX409';
            END;
            v_usd := round(v_size * v_rate, 4);
            IF v_usd <= 0 THEN
                RAISE EXCEPTION 'الفرق بعملة % أصغر من أن يُسجل محاسبياً.', l.currency_code
                    USING ERRCODE = 'FX409';
            END IF;
            INSERT INTO public.journal_entry_lines
                (entry_id, account_id, currency_id, debit, credit, exchange_rate,
                 description, debit_usd, credit_usd)
            VALUES
                (v_entry, CASE WHEN l.is_over THEN v_cash ELSE v_other END, l.currency_id,
                 v_size, 0, v_rate, 'Counted cash', v_usd, 0),
                (v_entry, CASE WHEN l.is_over THEN v_other ELSE v_cash END, l.currency_id,
                 0, v_size, v_rate, 'Counted cash', 0, v_usd);
            v_movement := public.record_cashbox_movement(
                l.cashbox_id, p_actor, CASE WHEN l.is_over THEN 'deposit' ELSE 'withdrawal' END,
                v_size, NULL, l.movement_key,
                CASE WHEN l.is_over THEN 'زيادة' ELSE 'عجز' END || ' عند إغلاق الصندوق');
            INSERT INTO public.cashbox_journal_links (cashbox_transaction_id, journal_entry_id)
            VALUES (v_movement, v_entry);
        END LOOP;
        UPDATE public.journal_entries SET entry_status = 'posted' WHERE entry_id = v_entry;
    END;
    $function$
"""

CLOSE = f"""
    CREATE FUNCTION public.finex_api_close_cashbox(p_counts jsonb, p_notes text)
    RETURNS integer
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    DECLARE
        v_actor public.users;
        v_notes text := nullif(btrim(p_notes), '');
        v_closing integer;
        v_differs boolean;
    BEGIN
        PERFORM finex_private.require_actor(public.finex_verified_actor(), NULL);
        SELECT * INTO STRICT v_actor FROM public.users
        WHERE user_id = public.finex_verified_actor() FOR SHARE;
        -- No movement from here on.
        PERFORM 1 FROM public.cashboxes
        WHERE user_id = v_actor.user_id AND is_active ORDER BY cashbox_id FOR UPDATE;
        IF EXISTS (SELECT 1 FROM public.cashbox_closings
                   WHERE user_id = v_actor.user_id AND {ACTIVE}) THEN
            RAISE EXCEPTION 'صندوقك مغلق أو ينتظر إغلاقه قرار المدير.' USING ERRCODE = 'FX409';
        END IF;
        IF EXISTS (SELECT 1 FROM public.vault_requests
                   WHERE user_id = v_actor.user_id AND status = 'pending') THEN
            RAISE EXCEPTION 'لديك طلب خزنة معلّق. ألغه أو انتظر قرار المدير قبل الإغلاق.'
                USING ERRCODE = 'FX409';
        END IF;

        -- NaN and Infinity are greater than any amount.
        IF jsonb_typeof(p_counts) IS DISTINCT FROM 'array' OR length(v_notes) > 500
           OR EXISTS (
               SELECT 1 FROM jsonb_to_recordset(p_counts)
                   AS x (currency_id integer, expected numeric, counted numeric)
               WHERE (x.counted >= 0 AND x.counted < 1e16
                      AND x.counted = round(x.counted, 2)) IS NOT TRUE)
           OR (SELECT array_agg(x.currency_id ORDER BY x.currency_id)
               FROM jsonb_to_recordset(p_counts) AS x (currency_id integer))
              IS DISTINCT FROM
              (SELECT array_agg(s.currency_id ORDER BY s.currency_id)
               FROM finex_private.cashbox_shift(v_actor.user_id) s) THEN
            RAISE EXCEPTION 'أدخل المبلغ المعدود لكل عملة في صندوقك.' USING ERRCODE = 'FX400';
        END IF;
        IF EXISTS (
            SELECT 1 FROM jsonb_to_recordset(p_counts)
                AS x (currency_id integer, expected numeric)
            JOIN finex_private.cashbox_shift(v_actor.user_id) s USING (currency_id)
            WHERE x.expected IS DISTINCT FROM s.balance) THEN
            RAISE EXCEPTION 'تغيّر رصيد صندوقك أثناء العد. حدّث الأرصدة وأعد العد.'
                USING ERRCODE = 'FX409';
        END IF;
        SELECT bool_or(x.counted <> x.expected) INTO v_differs
        FROM jsonb_to_recordset(p_counts) AS x (expected numeric, counted numeric);
        IF v_differs AND (length(v_notes) >= 5) IS NOT TRUE THEN
            RAISE EXCEPTION 'اكتب سبب العجز أو الزيادة (5 أحرف على الأقل).'
                USING ERRCODE = 'FX400';
        END IF;

        INSERT INTO public.cashbox_closings (branch_id, user_id, opened_at, notes)
        VALUES (v_actor.branch_id, v_actor.user_id,
                (SELECT max(reopened_at) FROM public.cashbox_closings
                 WHERE user_id = v_actor.user_id), v_notes)
        RETURNING closing_id INTO v_closing;
        INSERT INTO public.cashbox_closing_lines
            (closing_id, cashbox_id, currency_id, opening_balance, total_in, total_out,
             expected, counted)
        SELECT v_closing, s.cashbox_id, s.currency_id, s.opening_balance, s.total_in,
               s.total_out, s.balance, x.counted
        FROM finex_private.cashbox_shift(v_actor.user_id) s
        JOIN jsonb_to_recordset(p_counts) AS x (currency_id integer, counted numeric)
            USING (currency_id)
        ORDER BY s.cashbox_id;
        IF NOT v_differs OR v_actor.role = 'manager' THEN
            PERFORM finex_private.finish_cashbox_closing(v_closing, v_actor.user_id, NULL);
        ELSE
            PERFORM finex_private.notify_cashbox_closing(
                v_closing, v_actor.branch_id, 'closing_requested',
                finex_private.managers_to_notify(v_actor.branch_id, v_actor.user_id));
        END IF;
        RETURN v_closing;
    END;
    $function$
"""

DECIDE = """
    CREATE FUNCTION public.finex_api_decide_cashbox_closing(
        p_closing_id integer, p_approve boolean, p_reason text
    ) RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    DECLARE
        v_actor public.users;
        v_reason text := nullif(btrim(p_reason), '');
        c public.cashbox_closings;
    BEGIN
        PERFORM finex_private.require_actor(public.finex_verified_actor(), NULL);
        SELECT * INTO STRICT v_actor FROM public.users
        WHERE user_id = public.finex_verified_actor() FOR SHARE;
        IF v_actor.role <> 'manager' THEN
            RAISE EXCEPTION 'Only a manager decides' USING ERRCODE = '42501';
        END IF;
        IF p_approve IS NULL OR length(v_reason) NOT BETWEEN 5 AND 500
           OR NOT p_approve AND v_reason IS NULL THEN
            RAISE EXCEPTION 'السبب مطلوب (من 5 إلى 500 حرف).' USING ERRCODE = 'FX400';
        END IF;
        SELECT * INTO c FROM public.cashbox_closings
        WHERE closing_id = p_closing_id AND branch_id = v_actor.branch_id FOR UPDATE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'الإغلاق غير موجود في فرعك.' USING ERRCODE = 'FX404';
        END IF;
        IF c.status <> 'pending' THEN
            RAISE EXCEPTION 'تمت معالجة هذا الإغلاق مسبقاً.' USING ERRCODE = 'FX409';
        END IF;
        IF p_approve THEN
            PERFORM finex_private.finish_cashbox_closing(
                p_closing_id, v_actor.user_id, v_reason);
        ELSE
            UPDATE public.cashbox_closings
            SET status = 'rejected', decided_by = v_actor.user_id,
                decided_at = clock_timestamp(), decision_reason = v_reason
            WHERE closing_id = p_closing_id;
        END IF;
        PERFORM finex_private.notify_cashbox_closing(
            p_closing_id, c.branch_id,
            CASE WHEN p_approve THEN 'closing_approved' ELSE 'closing_rejected' END,
            ARRAY[c.user_id]);
    END;
    $function$
"""

CANCEL = """
    CREATE FUNCTION public.finex_api_cancel_cashbox_closing(p_closing_id integer)
    RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    DECLARE
        v_actor integer := public.finex_verified_actor();
        v_status text;
    BEGIN
        PERFORM finex_private.require_actor(v_actor, NULL);
        SELECT status INTO v_status FROM public.cashbox_closings
        WHERE closing_id = p_closing_id AND user_id = v_actor FOR UPDATE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'الإغلاق غير موجود.' USING ERRCODE = 'FX404';
        END IF;
        IF v_status <> 'pending' THEN
            RAISE EXCEPTION 'تمت معالجة هذا الإغلاق مسبقاً.' USING ERRCODE = 'FX409';
        END IF;
        UPDATE public.cashbox_closings
        SET status = 'cancelled', decided_by = v_actor, decided_at = clock_timestamp()
        WHERE closing_id = p_closing_id;
    END;
    $function$
"""

OPEN = """
    CREATE FUNCTION public.finex_api_open_shift(p_closing_id integer) RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    DECLARE
        v_actor integer := public.finex_verified_actor();
        c public.cashbox_closings;
    BEGIN
        PERFORM finex_private.require_actor(v_actor, NULL);
        SELECT * INTO c FROM public.cashbox_closings
        WHERE closing_id = p_closing_id AND user_id = v_actor FOR UPDATE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'الإغلاق غير موجود.' USING ERRCODE = 'FX404';
        END IF;
        IF c.status <> 'closed' THEN
            RAISE EXCEPTION 'صندوقك ليس مغلقاً.' USING ERRCODE = 'FX409';
        END IF;
        -- Repeating it changes nothing.
        IF c.reopened_at IS NULL THEN
            UPDATE public.cashbox_closings
            SET reopened_at = clock_timestamp(), last_movement_id = coalesce((
                SELECT max(t.cashbox_transaction_id) FROM public.cashbox_transactions t
                JOIN public.cashboxes b USING (cashbox_id) WHERE b.user_id = v_actor), 0)
            WHERE closing_id = p_closing_id;
        END IF;
    END;
    $function$
"""

OWN_SHIFT = f"""
    CREATE FUNCTION public.finex_api_cashbox_shift() RETURNS TABLE (
        opened_at timestamptz, active_closing_id integer, currencies json
    )
    LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    #variable_conflict use_column
    DECLARE
        v_actor integer := public.finex_verified_actor();
    BEGIN
        PERFORM finex_private.require_actor(v_actor, NULL);
        RETURN QUERY SELECT
            (SELECT max(reopened_at) FROM public.cashbox_closings WHERE user_id = v_actor),
            (SELECT closing_id FROM public.cashbox_closings
             WHERE user_id = v_actor AND {ACTIVE}),
            (SELECT json_agg(json_build_object(
                        'currency_id', s.currency_id, 'currency_code', c.currency_code,
                        'opening_balance', s.opening_balance::text,
                        'total_in', s.total_in::text, 'total_out', s.total_out::text,
                        'expected', s.balance::text)
                    ORDER BY c.exchange_priority, c.currency_id)
             FROM finex_private.cashbox_shift(v_actor) s
             JOIN public.currencies c ON c.currency_id = s.currency_id);
    END;
    $function$
"""

LIST = """
    CREATE FUNCTION public.finex_api_list_cashbox_closings(
        p_closing_id integer, p_status text, p_before_id integer, p_limit integer
    ) RETURNS TABLE (
        closing_id integer, status text, employee_id integer, employee_name text,
        opened_at timestamptz, created_at timestamptz, notes text, decided_by_name text,
        decided_at timestamptz, decision_reason text, journal_entry_id bigint,
        reopened_at timestamptz, currencies json
    )
    LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    #variable_conflict use_column
    DECLARE
        v_actor public.users;
    BEGIN
        PERFORM finex_private.require_actor(public.finex_verified_actor(), NULL);
        SELECT * INTO v_actor FROM public.users WHERE user_id = public.finex_verified_actor();
        RETURN QUERY
        SELECT c.closing_id, c.status::text, c.user_id, u.full_name::text, c.opened_at,
               c.created_at, c.notes::text, d.full_name::text, c.decided_at,
               c.decision_reason::text, c.entry_id, c.reopened_at,
               (SELECT json_agg(json_build_object(
                           'currency_id', l.currency_id, 'currency_code', cur.currency_code,
                           'opening_balance', l.opening_balance::text,
                           'total_in', l.total_in::text, 'total_out', l.total_out::text,
                           'expected', l.expected::text, 'counted', l.counted::text,
                           'difference', (l.counted - l.expected)::text)
                       ORDER BY cur.exchange_priority, cur.currency_id)
                FROM public.cashbox_closing_lines l
                JOIN public.currencies cur ON cur.currency_id = l.currency_id
                WHERE l.closing_id = c.closing_id)
        FROM public.cashbox_closings c
        JOIN public.users u ON u.user_id = c.user_id
        LEFT JOIN public.users d ON d.user_id = c.decided_by
        WHERE (c.user_id = v_actor.user_id
               OR v_actor.role = 'manager' AND c.branch_id = v_actor.branch_id)
          AND (p_closing_id IS NULL OR c.closing_id = p_closing_id)
          AND (p_status IS NULL OR c.status = p_status)
          AND (p_before_id IS NULL OR c.closing_id < p_before_id)
        ORDER BY c.closing_id DESC LIMIT p_limit;
    END;
    $function$
"""

# (function, text before, text after): each text occurs exactly once.
EDITS = (
    ("enforce_cashbox_owner",
     "            RAISE EXCEPTION 'Cashbox does not belong to the employee'",
     """            -- Cash that was missing at a closing, when the manager accepts it.
            IF NEW.transaction_id IS NULL AND NEW.transaction_type = 'withdrawal'
               AND EXISTS (SELECT 1 FROM public.cashbox_closing_lines l
                           JOIN public.cashbox_closings c USING (closing_id)
                           WHERE l.cashbox_id = NEW.cashbox_id
                             AND l.expected - l.counted = NEW.amount
                             AND l.movement_key = NEW.idempotency_key
                             AND c.status = 'closed' AND c.decided_by = NEW.user_id) THEN
                RETURN NEW;
            END IF;

            RAISE EXCEPTION 'Cashbox does not belong to the employee'"""),
    ("finex_api_list_vouchers",
     "CASE WHEN vr.request_id IS NOT NULL THEN 'vault'",
     """CASE WHEN cl.closing_id IS NOT NULL THEN 'closing_difference'
                        WHEN vr.request_id IS NOT NULL THEN 'vault'"""),
    ("finex_api_list_vouchers",
     """CASE WHEN vr.request_id IS NOT NULL
                        THEN concat_ws(""",
     """CASE WHEN cl.closing_id IS NOT NULL
                        THEN concat_ws(' — ', 'إغلاق صندوق ' || (
                                 SELECT w.full_name FROM public.users w
                                 WHERE w.user_id = cl.user_id), cl.notes)
                        WHEN vr.request_id IS NOT NULL
                        THEN concat_ws("""),
    ("finex_api_list_vouchers",
     "            LEFT JOIN public.vault_requests vr ON vr.entry_id = j.entry_id",
     """            LEFT JOIN public.vault_requests vr ON vr.entry_id = j.entry_id
            LEFT JOIN public.cashbox_closings cl ON cl.entry_id = j.entry_id"""),
    ("finex_api_list_vouchers",
     " OR vr.user_id = p_actor_id))",
     " OR vr.user_id = p_actor_id\n                         OR cl.user_id = p_actor_id))"),
)


def _earlier(name: str):
    """An earlier migration, for its definitions and helpers."""
    path = next(Path(__file__).parent.glob(f"{name}_*.py"))
    spec = importlib.util.spec_from_file_location(f"finex_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _edit_functions(reverse: bool) -> None:
    """CREATE OR REPLACE keeps the owner, the grants and SECURITY DEFINER."""
    helpers = _earlier("c5e1f8a2d394")
    for function, old, new in (reversed(EDITS) if reverse else EDITS):
        if reverse:
            old, new = new, old
        helpers._run(helpers._swap(helpers._definition(function), old, new, function))


def _set_texts(new: bool) -> None:
    first = _earlier("f4b9d2e6a815")
    added = first.NEW_TEXT + "".join(
        _earlier(name).NEW_TEXTS for name in ("b4e8d1c7f935", "e1a7c4d9b352"))
    function = _earlier("c3d9e5a7f148").TEXT.replace(
        "CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
    if function.count(first.FIRST_TEXT) != 1:
        raise RuntimeError("c3d9e5a7f148 has other texts than expected")
    op.execute(function.replace(
        first.FIRST_TEXT, added + (NEW_TEXTS if new else "") + first.FIRST_TEXT))


def _set_types(*added: str) -> None:
    first = _earlier("f4b9d2e6a815")
    first._set_types(first.NEW_TYPE, *_earlier("b4e8d1c7f935").NEW_TYPES,
                     *_earlier("e1a7c4d9b352").NEW_TYPES, *added)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    for code, name, kind, parent in (
        ("4300", "Cash Overages", "revenue", "4000"),
        ("5800", "Cash Shortages", "expense", "5000"),
    ):
        op.execute(f"""
            INSERT INTO public.accounts (account_code, account_name, account_type,
                                         parent_account_id)
            SELECT '{code}', '{name}', '{kind}', p.account_id
            FROM public.accounts p WHERE p.account_code = '{parent}'
              AND NOT EXISTS (SELECT 1 FROM public.accounts WHERE account_code = '{code}')
        """)
    for table in TABLES:
        op.execute(table)
    op.execute("CREATE UNIQUE INDEX uq_cashbox_closing_active ON public.cashbox_closings"
               f" (user_id) WHERE {ACTIVE}")
    op.execute("CREATE INDEX ix_cashbox_closings_branch ON public.cashbox_closings"
               " (branch_id, closing_id DESC)")
    op.execute("CREATE INDEX ix_cashbox_closings_user ON public.cashbox_closings"
               " (user_id, closing_id DESC)")
    op.execute("CREATE INDEX ix_cashbox_closing_lines_box ON public.cashbox_closing_lines"
               " (cashbox_id)")
    _set_types(*NEW_TYPES)
    _set_texts(new=True)
    for statement in (SHIFT, REQUIRE_OPEN, DIFFERENCES, NOTIFY, FINISH, CLOSE, DECIDE, CANCEL,
                      OPEN, OWN_SHIFT, LIST):
        # No driver parameters here, so that % stays as it is.
        op.get_bind().exec_driver_sql(statement.replace("%", "%%"))
    _edit_functions(reverse=False)
    op.execute("""
        CREATE TRIGGER trg_require_open_cashbox BEFORE INSERT ON public.cashbox_transactions
        FOR EACH ROW EXECUTE FUNCTION finex_private.require_open_cashbox()
    """)
    tables = "public.cashbox_closings, public.cashbox_closing_lines"
    op.execute(f"REVOKE ALL ON {tables} FROM PUBLIC")
    op.execute("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA finex_private FROM PUBLIC")
    functions = ", ".join(f"public.{name}" for name in API_FUNCTIONS)
    op.execute(f"REVOKE ALL ON FUNCTION {functions} FROM PUBLIC")
    op.execute(f"""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finex_app') THEN
                REVOKE ALL ON {tables} FROM finex_app;
                GRANT EXECUTE ON FUNCTION {functions} TO finex_app;
            END IF;
        END $$
    """)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM public.cashbox_closings WHERE status = 'pending') THEN
                RAISE EXCEPTION 'Decide the pending cashbox closings before the downgrade';
            END IF;
        END $$
    """)
    op.execute("DROP TRIGGER trg_require_open_cashbox ON public.cashbox_transactions")
    _edit_functions(reverse=True)
    for name in API_FUNCTIONS:
        op.execute(f"DROP FUNCTION public.{name}")
    for name in ("finish_cashbox_closing(integer, integer, text)",
                 "notify_cashbox_closing(integer, integer, text, integer[])",
                 "closing_differences(integer)", "require_open_cashbox()",
                 "cashbox_shift(integer)"):
        op.execute(f"DROP FUNCTION finex_private.{name}")
    op.execute("DROP TABLE public.cashbox_closing_lines")
    op.execute("DROP TABLE public.cashbox_closings")
    op.execute("DELETE FROM public.notifications WHERE notification_type IN ("
               + ", ".join(f"'{name}'" for name in NEW_TYPES) + ")")
    _set_texts(new=False)
    _set_types()
    op.execute("""
        DELETE FROM public.accounts a WHERE a.account_code IN ('4300', '5800')
          AND NOT EXISTS (SELECT 1 FROM public.journal_entry_lines l
                          WHERE l.account_id = a.account_id)
    """)
