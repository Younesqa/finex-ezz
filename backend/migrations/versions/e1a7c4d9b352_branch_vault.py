"""The vault of a branch, and the cash that moves between it and the employees' cashboxes

The vault is what f6c2d8a15b90 left as "previous branch cashboxes": one cashbox without an
employee for every branch and currency. Every branch gets the ones it lacks, and a trigger
gives them to new branches.

vault_requests holds every movement between the vault and the cashbox of an employee. An
employee asks for cash or wants to return some; a manager of the branch approves, which
moves the money, or rejects. A manager's own movement is posted at once. Each is one entry
with both sides in account 1100, because the cash stays in the branch, and two cashbox
movements. finex_private.post_vault_movement() alone posts them.

Only a manager, or whoever may manage cashboxes, reads the vault. Employees see their own
requests. The API account has no right on the table; the functions take the actor from
finex_verified_actor().

The list of vouchers gets the kind 'vault', enforce_cashbox_owner() lets an approved return
leave the employee's cashbox, and there are two more types of notifications, which name the
amount like those of large transfers.

Downgrade is refused while a request waits. It drops the requests; what they moved stays
posted, and the vaults with their cash stay, too.

Revision ID: e1a7c4d9b352
Revises: c8f5a2e6d149
Create Date: 2027-01-01
"""
import importlib.util
from pathlib import Path
from typing import Sequence, Union

from alembic import op


revision: str = "e1a7c4d9b352"
down_revision: Union[str, Sequence[str], None] = "c8f5a2e6d149"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


NEW_TYPES = ("vault_request", "vault_decision")

# The first %s is the amount with its currency, the second the direction.
NEW_TEXTS = """            ('vault_requested', 'طلب خزنة يحتاج موافقتك',
             'هناك طلب %2$s بقيمة %1$s. افتح طلبات الخزنة للموافقة أو الرفض.'),
            ('vault_approved', 'تمت الموافقة على طلب الخزنة',
             'وافق مدير الفرع على طلب %2$s بقيمة %1$s، وسُجلت الحركة في صندوقك.'),
            ('vault_rejected', 'رُفض طلب الخزنة',
             'رفض مدير الفرع طلب %2$s بقيمة %1$s. افتح الطلب لمعرفة السبب.'),
"""

# All of them, for the privileges and the downgrade.
API_FUNCTIONS = (
    "finex_api_request_vault_movement(text, integer, numeric, uuid, text)",
    "finex_api_decide_vault_request(integer, boolean, text)",
    "finex_api_cancel_vault_request(integer)",
    "finex_api_list_vault_requests(integer, text, integer, integer)",
    "finex_api_vault()",
    "finex_api_vault_statement(text, timestamptz, timestamptz, integer, integer)",
)

TABLE = """
    CREATE TABLE public.vault_requests (
        request_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        branch_id integer NOT NULL REFERENCES public.branches (branch_id),
        user_id integer NOT NULL REFERENCES public.users (user_id),
        currency_id integer NOT NULL REFERENCES public.currencies (currency_id),
        vault_id integer NOT NULL REFERENCES public.cashboxes (cashbox_id),
        cashbox_id integer NOT NULL REFERENCES public.cashboxes (cashbox_id),
        direction varchar(10) NOT NULL CHECK (direction IN ('from_vault', 'to_vault')),
        amount numeric(18,2) NOT NULL CHECK (amount > 0),
        notes varchar(500),
        status varchar(10) NOT NULL DEFAULT 'pending'
            CHECK (status IN ('pending', 'approved', 'rejected', 'cancelled')),
        request_key uuid NOT NULL UNIQUE,
        movement_key uuid NOT NULL UNIQUE DEFAULT gen_random_uuid(),
        created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        decided_by integer REFERENCES public.users (user_id),
        decided_at timestamptz,
        decision_reason varchar(500),
        entry_id bigint UNIQUE REFERENCES public.journal_entries (entry_id),
        CONSTRAINT chk_vault_request_decision CHECK (
            num_nonnulls(decided_by, decided_at) = CASE status WHEN 'pending' THEN 0 ELSE 2 END
            AND (status = 'approved') = (entry_id IS NOT NULL)
            AND (status <> 'rejected' OR decision_reason IS NOT NULL))
    )
"""

ENSURE_VAULT = """
    CREATE FUNCTION finex_private.ensure_branch_vault() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    BEGIN
        INSERT INTO public.cashboxes (branch_id, currency_id)
        SELECT NEW.branch_id, currency_id FROM public.currencies
        WHERE currency_code IN ('USD', 'ILS', 'JOD', 'EUR') ORDER BY currency_id
        ON CONFLICT (branch_id, currency_id) WHERE user_id IS NULL DO NOTHING;
        RETURN NULL;
    END;
    $function$
"""

NOTIFY = """
    CREATE FUNCTION finex_private.notify_vault_request(
        r public.vault_requests, p_text text, p_users integer[]
    ) RETURNS void
    LANGUAGE sql SET search_path = pg_catalog, pg_temp
    AS $function$
        INSERT INTO public.notifications
            (user_id, branch_id, for_managers, notification_type, event_key, title, message,
             action_type, action_id, created_at)
        SELECT u.user_id, u.branch_id, p_text = 'vault_requested',
               CASE WHEN p_text = 'vault_requested' THEN 'vault_request'
                    ELSE 'vault_decision' END,
               format('%s:%s', p_text, r.request_id), x.title,
               format(x.message,
                      to_char(r.amount, 'FM999,999,999,999,999,990.00') || ' '
                          || c.currency_code,
                      CASE r.direction WHEN 'from_vault' THEN 'تغذية صندوق من الخزنة'
                                       ELSE 'إعادة مبلغ إلى الخزنة' END),
               'vault_request', r.request_id, clock_timestamp()
        FROM public.users u, public.currencies c, finex_private.notification_text(p_text) x
        WHERE u.user_id = ANY (p_users) AND u.is_active AND u.branch_id = r.branch_id
          AND c.currency_id = r.currency_id
        ORDER BY u.user_id
        ON CONFLICT (user_id, event_key) DO NOTHING
    $function$
"""

POST = """
    CREATE FUNCTION finex_private.post_vault_movement(
        p_request_id integer, p_actor integer, p_reason text
    ) RETURNS void
    -- validate_journal_posting() finds its tables only with public in the path.
    LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp
    AS $function$
    DECLARE
        r public.vault_requests;
        v_code text;
        v_balance numeric;
        v_cash bigint;
        v_rate numeric;
        v_usd numeric(20, 4);
        v_entry bigint;
        v_side record;
        v_movement integer;
    BEGIN
        SELECT * INTO STRICT r FROM public.vault_requests
        WHERE request_id = p_request_id AND status = 'pending' FOR UPDATE;
        SELECT currency_code INTO STRICT v_code FROM public.currencies
        WHERE currency_id = r.currency_id;

        -- Both, always in the same order.
        PERFORM 1 FROM public.cashboxes
        WHERE cashbox_id IN (r.vault_id, r.cashbox_id) ORDER BY cashbox_id FOR UPDATE;
        IF (SELECT count(*) FROM public.cashboxes
            WHERE cashbox_id IN (r.vault_id, r.cashbox_id) AND is_active
              AND branch_id = r.branch_id) <> 2 THEN
            RAISE EXCEPTION 'صندوق الموظف لم يعد نشطاً في هذا الفرع. لا يمكن تنفيذ الطلب.'
                USING ERRCODE = 'FX409';
        END IF;
        SELECT balance INTO v_balance FROM public.cashboxes
        WHERE cashbox_id = CASE r.direction WHEN 'from_vault' THEN r.vault_id
                                            ELSE r.cashbox_id END;
        IF v_balance < r.amount THEN
            RAISE EXCEPTION 'رصيد % غير كافٍ. المتاح: % %',
                CASE r.direction WHEN 'from_vault' THEN 'الخزنة' ELSE 'الصندوق' END,
                v_balance, v_code USING ERRCODE = 'FX409';
        END IF;

        SELECT account_id INTO STRICT v_cash FROM public.accounts
        WHERE account_code = '1100' AND is_active;
        BEGIN
            v_rate := public.get_accounting_usd_rate(
                r.currency_id, r.branch_id, CURRENT_TIMESTAMP);
        EXCEPTION WHEN raise_exception THEN
            RAISE EXCEPTION 'لا يوجد سعر تقييم رسمي سارٍ لعملة % في فرعك.', v_code
                USING ERRCODE = 'FX409';
        END;
        v_usd := round(r.amount * v_rate, 4);
        IF v_usd <= 0 THEN
            RAISE EXCEPTION 'المبلغ أصغر من أن يُسجل محاسبياً.' USING ERRCODE = 'FX400';
        END IF;

        INSERT INTO public.journal_entries
            (entry_number, branch_id, created_by, description, entry_status)
        VALUES ('CBX-' || upper(replace(r.movement_key::text, '-', '')), r.branch_id, p_actor,
                CASE r.direction WHEN 'from_vault' THEN 'Cash from the vault to a cashbox'
                                 ELSE 'Cash from a cashbox to the vault' END, 'draft')
        RETURNING entry_id INTO v_entry;
        INSERT INTO public.journal_entry_lines
            (entry_id, account_id, currency_id, debit, credit, exchange_rate,
             description, debit_usd, credit_usd)
        VALUES
            (v_entry, v_cash, r.currency_id, r.amount, 0, v_rate,
             CASE r.direction WHEN 'from_vault' THEN 'Cashbox' ELSE 'Vault' END, v_usd, 0),
            (v_entry, v_cash, r.currency_id, 0, r.amount, v_rate,
             CASE r.direction WHEN 'from_vault' THEN 'Vault' ELSE 'Cashbox' END, 0, v_usd);

        -- Before the movements: enforce_cashbox_owner() looks for the approved request.
        UPDATE public.vault_requests
        SET status = 'approved', decided_by = p_actor, decided_at = clock_timestamp(),
            decision_reason = p_reason, entry_id = v_entry
        WHERE request_id = r.request_id;

        FOR v_side IN
            SELECT r.vault_id AS box, r.direction = 'to_vault' AS gets,
                   gen_random_uuid() AS key
            UNION ALL
            SELECT r.cashbox_id, r.direction = 'from_vault', r.movement_key
            ORDER BY gets    -- the cash leaves first
        LOOP
            v_movement := public.record_cashbox_movement(
                v_side.box, p_actor, CASE WHEN v_side.gets THEN 'deposit' ELSE 'withdrawal' END,
                r.amount, NULL, v_side.key,
                concat_ws(' — ', CASE r.direction WHEN 'from_vault' THEN 'تغذية من الخزنة'
                                                  ELSE 'إعادة إلى الخزنة' END,
                          (SELECT full_name FROM public.users WHERE user_id = r.user_id),
                          r.notes));
            INSERT INTO public.cashbox_journal_links (cashbox_transaction_id, journal_entry_id)
            VALUES (v_movement, v_entry);
        END LOOP;
        UPDATE public.journal_entries SET entry_status = 'posted' WHERE entry_id = v_entry;
    END;
    $function$
"""

REQUEST = """
    CREATE FUNCTION public.finex_api_request_vault_movement(
        p_direction text, p_currency_id integer, p_amount numeric, p_key uuid, p_notes text,
        OUT o_request_id integer, OUT o_already_processed boolean
    )
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    DECLARE
        v_actor public.users;
        v_notes text := nullif(btrim(p_notes), '');
        v_box record;
        v_vault integer;
        r public.vault_requests;
    BEGIN
        PERFORM finex_private.require_actor(public.finex_verified_actor(), NULL);
        -- The branch stays the same until the end.
        SELECT * INTO STRICT v_actor FROM public.users
        WHERE user_id = public.finex_verified_actor() FOR SHARE;
        -- NaN and Infinity are greater than any amount.
        IF p_amount IS NULL OR p_amount <= 0 OR p_amount >= 1e16
           OR p_amount <> round(p_amount, 2) THEN
            RAISE EXCEPTION 'المبلغ غير صالح.' USING ERRCODE = 'FX400';
        END IF;
        IF p_key IS NULL OR p_direction IS NULL
           OR p_direction NOT IN ('from_vault', 'to_vault') OR length(v_notes) > 500 THEN
            RAISE EXCEPTION 'بيانات الطلب غير صالحة.' USING ERRCODE = 'FX400';
        END IF;

        PERFORM pg_advisory_xact_lock(hashtextextended(p_key::text, 0));
        SELECT * INTO r FROM public.vault_requests WHERE request_key = p_key;
        IF FOUND THEN
            IF (r.user_id, r.direction, r.currency_id, r.amount)
               IS DISTINCT FROM (v_actor.user_id, p_direction, p_currency_id, p_amount)
               OR r.notes IS DISTINCT FROM v_notes THEN
                RAISE EXCEPTION 'استُخدم مفتاح العملية من قبل لعملية مختلفة.'
                    USING ERRCODE = 'FX412';
            END IF;
            o_request_id := r.request_id;
            o_already_processed := true;
            RETURN;
        END IF;

        -- Both, in the order of post_vault_movement(). The foreign keys of the new row would
        -- otherwise lock them weakly first, and two requests could wait for each other.
        PERFORM 1 FROM public.cashboxes
        WHERE branch_id = v_actor.branch_id AND currency_id = p_currency_id AND is_active
          AND (user_id = v_actor.user_id OR user_id IS NULL)
        ORDER BY cashbox_id FOR UPDATE;
        SELECT cashbox_id, balance INTO v_box FROM public.cashboxes
        WHERE user_id = v_actor.user_id AND branch_id = v_actor.branch_id
          AND currency_id = p_currency_id AND is_active;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'لا يوجد لك صندوق نشط بهذه العملة.' USING ERRCODE = 'FX404';
        END IF;
        SELECT cashbox_id INTO v_vault FROM public.cashboxes
        WHERE user_id IS NULL AND branch_id = v_actor.branch_id
          AND currency_id = p_currency_id AND is_active;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'لا توجد خزنة نشطة بهذه العملة في فرعك.' USING ERRCODE = 'FX404';
        END IF;
        IF p_direction = 'to_vault' AND v_box.balance < p_amount THEN
            RAISE EXCEPTION 'رصيد صندوقك غير كافٍ. المتاح: %', v_box.balance
                USING ERRCODE = 'FX409';
        END IF;

        INSERT INTO public.vault_requests
            (branch_id, user_id, currency_id, vault_id, cashbox_id, direction, amount, notes,
             request_key)
        VALUES (v_actor.branch_id, v_actor.user_id, p_currency_id, v_vault, v_box.cashbox_id,
                p_direction, p_amount, v_notes, p_key)
        ON CONFLICT (cashbox_id, direction) WHERE status = 'pending' DO NOTHING
        RETURNING * INTO r;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'لديك طلب مماثل بهذه العملة بانتظار المدير. ألغه أو انتظر القرار.'
                USING ERRCODE = 'FX409';
        END IF;
        IF v_actor.role = 'manager' THEN
            PERFORM finex_private.post_vault_movement(r.request_id, v_actor.user_id, NULL);
        ELSE
            PERFORM finex_private.notify_vault_request(r, 'vault_requested',
                finex_private.managers_to_notify(r.branch_id, r.user_id));
        END IF;
        o_request_id := r.request_id;
        o_already_processed := false;
    END;
    $function$
"""

DECIDE = """
    CREATE FUNCTION public.finex_api_decide_vault_request(
        p_request_id integer, p_approve boolean, p_reason text
    ) RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    DECLARE
        v_actor public.users;
        v_reason text := nullif(btrim(p_reason), '');
        r public.vault_requests;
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
        SELECT * INTO r FROM public.vault_requests
        WHERE request_id = p_request_id AND branch_id = v_actor.branch_id FOR UPDATE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'الطلب غير موجود في فرعك.' USING ERRCODE = 'FX404';
        END IF;
        IF r.status <> 'pending' THEN
            RAISE EXCEPTION 'تمت معالجة هذا الطلب مسبقاً.' USING ERRCODE = 'FX409';
        END IF;
        IF p_approve THEN
            PERFORM finex_private.post_vault_movement(r.request_id, v_actor.user_id, v_reason);
        ELSE
            UPDATE public.vault_requests
            SET status = 'rejected', decided_by = v_actor.user_id,
                decided_at = clock_timestamp(), decision_reason = v_reason
            WHERE request_id = r.request_id;
        END IF;
        PERFORM finex_private.notify_vault_request(
            r, CASE WHEN p_approve THEN 'vault_approved' ELSE 'vault_rejected' END,
            ARRAY[r.user_id]);
    END;
    $function$
"""

CANCEL = """
    CREATE FUNCTION public.finex_api_cancel_vault_request(p_request_id integer) RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    DECLARE
        v_actor integer := public.finex_verified_actor();
        v_status text;
    BEGIN
        PERFORM finex_private.require_actor(v_actor, NULL);
        SELECT status INTO v_status FROM public.vault_requests
        WHERE request_id = p_request_id AND user_id = v_actor FOR UPDATE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'الطلب غير موجود.' USING ERRCODE = 'FX404';
        END IF;
        IF v_status <> 'pending' THEN
            RAISE EXCEPTION 'تمت معالجة هذا الطلب مسبقاً.' USING ERRCODE = 'FX409';
        END IF;
        UPDATE public.vault_requests
        SET status = 'cancelled', decided_by = v_actor, decided_at = clock_timestamp()
        WHERE request_id = p_request_id;
    END;
    $function$
"""

LIST = """
    CREATE FUNCTION public.finex_api_list_vault_requests(
        p_request_id integer, p_status text, p_before_id integer, p_limit integer
    ) RETURNS TABLE (
        request_id integer, direction text, currency_code text, amount numeric, notes text,
        status text, requested_by integer, requested_by_name text, created_at timestamptz,
        decided_by_name text, decided_at timestamptz, decision_reason text,
        journal_entry_id bigint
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
        SELECT r.request_id, r.direction::text, c.currency_code::text, r.amount, r.notes::text,
               r.status::text, r.user_id, u.full_name::text, r.created_at, d.full_name::text,
               r.decided_at, r.decision_reason::text, r.entry_id
        FROM public.vault_requests r
        JOIN public.currencies c ON c.currency_id = r.currency_id
        JOIN public.users u ON u.user_id = r.user_id
        LEFT JOIN public.users d ON d.user_id = r.decided_by
        WHERE (r.user_id = v_actor.user_id
               OR v_actor.role = 'manager' AND r.branch_id = v_actor.branch_id)
          AND (p_request_id IS NULL OR r.request_id = p_request_id)
          AND (p_status IS NULL OR r.status = p_status)
          AND (p_before_id IS NULL OR r.request_id < p_before_id)
        ORDER BY r.request_id DESC LIMIT p_limit;
    END;
    $function$
"""

VAULT = """
    CREATE FUNCTION public.finex_api_vault() RETURNS TABLE (
        branch_id integer, branch_name text, cashbox_id integer, balance numeric,
        currency_id integer, currency_code text, currency_name text, currency_symbol text,
        accounting_enabled boolean
    )
    LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    #variable_conflict use_column
    BEGIN
        PERFORM finex_private.require_actor(
            public.finex_verified_actor(), 'can_manage_cashboxes');
        RETURN QUERY
        SELECT b.branch_id, b.branch_name::text, v.cashbox_id, v.balance, c.currency_id,
               c.currency_code::text, c.currency_name::text, c.currency_symbol::text,
               public.has_accounting_valuation(c.currency_id, b.branch_id::integer)
        FROM public.users u
        JOIN public.branches b ON b.branch_id = u.branch_id
        JOIN public.cashboxes v ON v.branch_id = b.branch_id AND v.user_id IS NULL
                               AND v.is_active
        JOIN public.currencies c ON c.currency_id = v.currency_id
        WHERE u.user_id = public.finex_verified_actor()
        ORDER BY c.exchange_priority, c.currency_id;
    END;
    $function$
"""

# As finex_api_cashbox_statement(), for the one vault of the branch in each currency.
STATEMENT = """
    CREATE FUNCTION public.finex_api_vault_statement(
        p_currency_code text, p_from timestamptz, p_to timestamptz, p_skip integer,
        p_limit integer
    ) RETURNS TABLE (currencies json, movements json)
    LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    BEGIN
        PERFORM finex_private.require_actor(
            public.finex_verified_actor(), 'can_manage_cashboxes');
        RETURN QUERY
        WITH boxes AS (
            SELECT v.cashbox_id, v.balance, b.branch_name, c.currency_code,
                   c.exchange_priority
            FROM public.users u
            JOIN public.branches b ON b.branch_id = u.branch_id
            JOIN public.cashboxes v ON v.branch_id = b.branch_id AND v.user_id IS NULL
            JOIN public.currencies c ON c.currency_id = v.currency_id
            WHERE u.user_id = public.finex_verified_actor()
              AND (p_currency_code IS NULL OR c.currency_code = p_currency_code)
        ),
        moves AS (
            SELECT t.*, (p_to IS NULL OR t.created_at < p_to) AS in_period,
                   CASE WHEN t.transaction_type = 'deposit'
                        THEN t.amount ELSE -t.amount END AS delta
            FROM public.cashbox_transactions t JOIN boxes USING (cashbox_id)
            WHERE p_from IS NULL OR t.created_at >= p_from
        ),
        sums AS (
            SELECT cashbox_id, sum(delta) AS since_start,
                   sum(delta) FILTER (WHERE NOT in_period) AS after_end,
                   sum(delta) FILTER (WHERE in_period AND delta > 0) AS total_in,
                   -sum(delta) FILTER (WHERE in_period AND delta < 0) AS total_out,
                   count(*) FILTER (WHERE in_period) AS movement_count
            FROM moves GROUP BY cashbox_id
        ),
        totals AS (
            SELECT b.currency_code, b.exchange_priority,
                   (b.balance - coalesce(s.since_start, 0))::text AS opening_balance,
                   coalesce(s.total_in, 0.00)::text AS total_in,
                   coalesce(s.total_out, 0.00)::text AS total_out,
                   (b.balance - coalesce(s.after_end, 0))::text AS closing_balance,
                   coalesce(s.movement_count, 0) AS movement_count
            FROM boxes b LEFT JOIN sums s USING (cashbox_id)
        ),
        page AS (
            SELECT m.cashbox_transaction_id, b.currency_code, b.branch_name,
                   m.transaction_type, m.amount::text, m.balance_before::text,
                   m.balance_after::text, m.notes, m.created_at,
                   actor.full_name AS performed_by, NULL::text AS transfer_reference,
                   j.entry_number AS journal_entry_number
            FROM moves m
            JOIN boxes b USING (cashbox_id)
            JOIN public.users actor ON actor.user_id = m.user_id
            LEFT JOIN public.cashbox_journal_links l
                   ON l.cashbox_transaction_id = m.cashbox_transaction_id
            LEFT JOIN public.journal_entries j ON j.entry_id = l.journal_entry_id
            WHERE m.in_period
            ORDER BY m.cashbox_transaction_id DESC OFFSET p_skip LIMIT p_limit
        )
        SELECT (SELECT json_agg(t ORDER BY t.exchange_priority) FROM totals t),
               (SELECT json_agg(p ORDER BY p.cashbox_transaction_id DESC) FROM page p);
    END;
    $function$
"""

# (function, text before, text after): each text occurs exactly once.
EDITS = (
    ("enforce_cashbox_owner",
     "            RAISE EXCEPTION 'Cashbox does not belong to the employee'",
     """            -- What an employee returns to the vault, when the manager approves it.
            IF NEW.transaction_id IS NULL AND NEW.transaction_type = 'withdrawal'
               AND EXISTS (SELECT 1 FROM public.vault_requests
                           WHERE cashbox_id = NEW.cashbox_id AND amount = NEW.amount
                             AND movement_key = NEW.idempotency_key
                             AND direction = 'to_vault' AND status = 'approved'
                             AND decided_by = NEW.user_id) THEN
                RETURN NEW;
            END IF;

            RAISE EXCEPTION 'Cashbox does not belong to the employee'"""),
    ("finex_api_list_vouchers",
     "CASE WHEN ob.entry_id = j.entry_id THEN 'opening_balance'",
     """CASE WHEN vr.request_id IS NOT NULL THEN 'vault'
                        WHEN ob.entry_id = j.entry_id THEN 'opening_balance'"""),
    ("finex_api_list_vouchers",
     "CASE WHEN ob.opening_id IS NOT NULL",
     """CASE WHEN vr.request_id IS NOT NULL
                        THEN concat_ws(' — ', CASE vr.direction
                                 WHEN 'from_vault' THEN 'تغذية من الخزنة إلى صندوق '
                                 ELSE 'إعادة إلى الخزنة من صندوق ' END || (
                                 SELECT w.full_name FROM public.users w
                                 WHERE w.user_id = vr.user_id), vr.notes)
                        WHEN ob.opening_id IS NOT NULL"""),
    ("finex_api_list_vouchers",
     "              ON j.entry_id IN (ob.entry_id, ob.void_entry_id)",
     """              ON j.entry_id IN (ob.entry_id, ob.void_entry_id)
            LEFT JOIN public.vault_requests vr ON vr.entry_id = j.entry_id"""),
    ("finex_api_list_vouchers",
     "                         OR y.created_by = p_actor_id))",
     "                         OR y.created_by = p_actor_id OR vr.user_id = p_actor_id))"),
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
    first, before = _earlier("f4b9d2e6a815"), _earlier("b4e8d1c7f935")
    function = _earlier("c3d9e5a7f148").TEXT.replace(
        "CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
    if function.count(first.FIRST_TEXT) != 1:
        raise RuntimeError("c3d9e5a7f148 has other texts than expected")
    op.execute(function.replace(
        first.FIRST_TEXT, first.NEW_TEXT + before.NEW_TEXTS + (NEW_TEXTS if new else "")
        + first.FIRST_TEXT))


def _set_types(*added: str) -> None:
    first, before = _earlier("f4b9d2e6a815"), _earlier("b4e8d1c7f935")
    first._set_types(first.NEW_TYPE, *before.NEW_TYPES, *added)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    op.execute("""
        INSERT INTO public.cashboxes (branch_id, currency_id)
        SELECT b.branch_id, c.currency_id FROM public.branches b, public.currencies c
        WHERE c.currency_code IN ('USD', 'ILS', 'JOD', 'EUR')
        ORDER BY b.branch_id, c.currency_id
        ON CONFLICT (branch_id, currency_id) WHERE user_id IS NULL DO NOTHING
    """)
    op.execute(ENSURE_VAULT)
    op.execute("""
        CREATE TRIGGER trg_ensure_branch_vault AFTER INSERT ON public.branches
        FOR EACH ROW EXECUTE FUNCTION finex_private.ensure_branch_vault()
    """)
    op.execute(TABLE)
    op.execute("CREATE UNIQUE INDEX uq_vault_request_pending ON public.vault_requests"
               " (cashbox_id, direction) WHERE status = 'pending'")
    op.execute("CREATE INDEX ix_vault_requests_branch ON public.vault_requests"
               " (branch_id, request_id DESC)")
    op.execute("CREATE INDEX ix_vault_requests_user ON public.vault_requests"
               " (user_id, request_id DESC)")
    _set_types(*NEW_TYPES)
    _set_texts(new=True)
    for statement in (NOTIFY, POST, REQUEST, DECIDE, CANCEL, LIST, VAULT, STATEMENT):
        # No driver parameters here, so that % stays as it is.
        op.get_bind().exec_driver_sql(statement.replace("%", "%%"))
    _edit_functions(reverse=False)
    op.execute("REVOKE ALL ON public.vault_requests FROM PUBLIC")
    op.execute("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA finex_private FROM PUBLIC")
    functions = ", ".join(f"public.{name}" for name in API_FUNCTIONS)
    op.execute(f"REVOKE ALL ON FUNCTION {functions} FROM PUBLIC")
    op.execute(f"""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finex_app') THEN
                REVOKE ALL ON public.vault_requests FROM finex_app;
                GRANT EXECUTE ON FUNCTION {functions} TO finex_app;
            END IF;
        END $$
    """)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM public.vault_requests WHERE status = 'pending') THEN
                RAISE EXCEPTION 'Decide the pending vault requests before the downgrade';
            END IF;
        END $$
    """)
    op.execute("DROP TRIGGER trg_ensure_branch_vault ON public.branches")
    op.execute("DROP FUNCTION finex_private.ensure_branch_vault()")
    _edit_functions(reverse=True)
    for name in API_FUNCTIONS:
        op.execute(f"DROP FUNCTION public.{name}")
    op.execute("DROP FUNCTION finex_private.post_vault_movement(integer, integer, text)")
    op.execute("DROP FUNCTION finex_private.notify_vault_request(public.vault_requests, text,"
               " integer[])")
    op.execute("DROP TABLE public.vault_requests")
    op.execute("DELETE FROM public.notifications WHERE notification_type IN ("
               + ", ".join(f"'{name}'" for name in NEW_TYPES) + ")")
    _set_texts(new=False)
    _set_types()
