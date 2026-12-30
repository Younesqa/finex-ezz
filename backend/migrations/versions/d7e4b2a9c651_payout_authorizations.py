"""A transfer is paid at its receiving branch, or elsewhere once that branch approved it

payout_authorizations keeps every request of another branch to pay a transfer: who asked
and why, who decided, until when an approval counts, and which payout used it. The API
account cannot touch the table. It calls
- finex_api_request_payout_authorization(): payout staff of the branch that wants to pay
  name the transfer by its reference. The receiving branch comes from the transfer;
- finex_api_decide_payout_authorization(): an active manager of the receiving branch
  approves, for 24 hours and one payout, or rejects;
- finex_api_list_payout_authorizations(): what the actor's branch asked or has to decide.
The actor is finex_verified_actor(), never a parameter.

finex_api_payout_transfer() now demands that proof for p_actor_id and the permission to
pay out, and at any other branch than the receiving one a valid authorization. The payout
itself, finex_payout_transfer_mc(), is unchanged. Triggers of transfer_details use up the
authorization in the payout's own transaction, whichever function pays, and close the
others when a transfer is paid or cancelled. They also keep the receiving branch: the API
account may set it only in the transaction that creates the transfer.

payout_authorization_events gets one row for every step, written by a trigger. Neither
table loses a row, not even by its owner.

No row that exists is changed. An unpaid transfer without a receiving branch cannot be
paid until the owner of the database has entered one; the upgrade warns if there are any.

Lock order: the actor, the transaction, its transfer_details, its authorizations, the
cashbox. An approval counts while its manager is an active manager of the receiving branch.

Downgrade restores finex_api_payout_transfer(). It is refused while there are requests.

Revision ID: d7e4b2a9c651
Revises: c6f2a8d4e137
Create Date: 2026-12-22
"""
from typing import Sequence, Union

from alembic import op


revision: str = "d7e4b2a9c651"
down_revision: Union[str, Sequence[str], None] = "c6f2a8d4e137"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# What an authorization is worth now, whatever its row still says.
STATE = """
    CREATE FUNCTION finex_private.payout_authorization_state(a public.payout_authorizations)
    RETURNS text
    LANGUAGE sql VOLATILE SET search_path = pg_catalog, pg_temp
    AS $function$
        SELECT CASE
            WHEN a.status <> 'approved' THEN a.status
            WHEN a.expires_at <= clock_timestamp() THEN 'expired'
            WHEN NOT EXISTS (
                SELECT 1 FROM public.users u
                WHERE u.user_id = a.decided_by_user_id AND u.role = 'manager'
                  AND u.is_active AND u.branch_id = a.receiving_branch_id) THEN 'invalid'
            ELSE 'approved' END
    $function$
"""

GUARD = """
    CREATE FUNCTION finex_private.guard_payout_authorization() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp
    AS $function$
    DECLARE
        c_decision CONSTANT text[] := ARRAY[
            'status', 'decided_by_user_id', 'decided_at', 'decision_reason', 'expires_at'];
        c_use CONSTANT text[] := ARRAY[
            'status', 'used_by_user_id', 'used_at', 'payout_entry_id'];
        v_actor integer := public.finex_verified_actor();
    BEGIN
        IF TG_OP = 'INSERT' THEN
            IF NEW.status = 'pending' AND NEW.requested_by_user_id = v_actor THEN
                RETURN NEW;
            END IF;
            RAISE EXCEPTION 'An authorization starts as a request of the verified actor'
                USING ERRCODE = '42501';
        ELSIF TG_OP = 'UPDATE' THEN
            IF OLD.status = 'pending' AND NEW.status IN ('approved', 'rejected')
               AND to_jsonb(NEW) - c_decision = to_jsonb(OLD) - c_decision THEN
                IF NEW.decided_by_user_id = v_actor AND EXISTS (
                    SELECT 1 FROM public.users u
                    WHERE u.user_id = v_actor AND u.role = 'manager' AND u.is_active
                      AND u.branch_id = NEW.receiving_branch_id) THEN
                    RETURN NEW;
                END IF;
                RAISE EXCEPTION 'Only a verified manager of the receiving branch decides'
                    USING ERRCODE = '42501';
            END IF;
            IF OLD.status = 'approved' AND NEW.status = 'used'
               AND NEW.used_by_user_id = v_actor
               AND finex_private.payout_authorization_state(OLD) = 'approved'
               AND to_jsonb(NEW) - c_use = to_jsonb(OLD) - c_use THEN
                RETURN NEW;
            END IF;
            IF (OLD.status IN ('pending', 'approved') AND NEW.status = 'invalid'
                OR OLD.status = 'approved' AND NEW.status = 'expired'
                   AND OLD.expires_at <= clock_timestamp())
               AND to_jsonb(NEW) - 'status' = to_jsonb(OLD) - 'status' THEN
                RETURN NEW;
            END IF;
        END IF;
        RAISE EXCEPTION 'Payout authorizations are final and never deleted'
            USING ERRCODE = 'FX409';
    END;
    $function$
"""

RECORD = """
    CREATE FUNCTION finex_private.record_payout_authorization() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    BEGIN
        INSERT INTO public.payout_authorization_events
            (authorization_id, transaction_id, receiving_branch_id, payout_branch_id,
             requested_by_user_id, decided_by_user_id, actor_user_id, action, reason,
             payout_entry_id)
        VALUES (NEW.authorization_id, NEW.transaction_id, NEW.receiving_branch_id,
                NEW.payout_branch_id, NEW.requested_by_user_id, NEW.decided_by_user_id,
                nullif(public.finex_verified_actor(), 0),
                CASE NEW.status WHEN 'pending' THEN 'requested' ELSE NEW.status END,
                CASE WHEN NEW.status IN ('approved', 'rejected') THEN NEW.decision_reason
                     ELSE NEW.reason END,
                NEW.payout_entry_id);
        RETURN NULL;
    END;
    $function$
"""

KEEP_EVENTS = """
    CREATE FUNCTION finex_private.keep_payout_authorization_events() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp
    AS $function$
    BEGIN
        RAISE EXCEPTION 'Audit events are never changed or deleted' USING ERRCODE = 'FX409';
    END;
    $function$
"""

# Shared by whoever asks and whoever pays. The lock keeps the rights until the commit.
LOCK_ACTOR = """
    CREATE FUNCTION finex_private.lock_payout_actor() RETURNS public.users
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp
    AS $function$
    DECLARE
        v_actor public.users;
    BEGIN
        SELECT * INTO v_actor FROM public.users
        WHERE user_id = public.finex_verified_actor() FOR SHARE;
        IF NOT FOUND OR NOT v_actor.is_active OR v_actor.must_change_password
           OR NOT (v_actor.role = 'manager' OR v_actor.can_payout_transfers) THEN
            RAISE EXCEPTION 'Not authorized to pay out transfers' USING ERRCODE = '42501';
        END IF;
        RETURN v_actor;
    END;
    $function$
"""

# Expired approvals must not block a new one.
CLOSE_STALE = """
    CREATE FUNCTION finex_private.close_stale_payout_authorizations(p_transaction_id integer)
    RETURNS void
    LANGUAGE sql SET search_path = pg_catalog, pg_temp
    AS $function$
        UPDATE public.payout_authorizations a
        SET status = finex_private.payout_authorization_state(a)
        WHERE a.transaction_id = p_transaction_id AND a.status = 'approved'
          AND finex_private.payout_authorization_state(a) <> 'approved'
    $function$
"""

REQUEST = """
    CREATE FUNCTION public.finex_api_request_payout_authorization(
        p_transfer_reference text, p_reason text
    ) RETURNS integer
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    DECLARE
        v_actor public.users := finex_private.lock_payout_actor();
        t public.transactions;
        d public.transfer_details;
        v_id integer;
    BEGIN
        SELECT * INTO t FROM public.transactions
        WHERE transfer_reference = p_transfer_reference FOR UPDATE;
        SELECT * INTO d FROM public.transfer_details
        WHERE transaction_id = t.transaction_id FOR UPDATE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'transfer_not_found' USING ERRCODE = 'FX404';
        END IF;
        IF d.receiving_branch_id IS NULL THEN
            RAISE EXCEPTION 'no_receiving_branch' USING ERRCODE = 'FX409';
        END IF;
        IF d.receiving_branch_id = v_actor.branch_id THEN
            RAISE EXCEPTION 'is_receiving_branch' USING ERRCODE = 'FX409';
        END IF;
        IF t.transaction_status <> 'approved' OR d.payout_status <> 'pending' THEN
            RAISE EXCEPTION 'transfer_not_payable' USING ERRCODE = 'FX409';
        END IF;
        PERFORM 1 FROM public.branches
        WHERE branch_id = v_actor.branch_id AND is_active FOR SHARE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'branch_inactive' USING ERRCODE = 'FX409';
        END IF;
        IF p_reason IS NULL OR length(btrim(p_reason)) NOT BETWEEN 5 AND 500 THEN
            RAISE EXCEPTION 'reason_required' USING ERRCODE = 'FX409';
        END IF;
        PERFORM finex_private.close_stale_payout_authorizations(t.transaction_id);
        PERFORM 1 FROM public.payout_authorizations
        WHERE transaction_id = t.transaction_id AND payout_branch_id = v_actor.branch_id
          AND status IN ('pending', 'approved');
        IF FOUND THEN
            RAISE EXCEPTION 'already_requested' USING ERRCODE = 'FX409';
        END IF;
        INSERT INTO public.payout_authorizations
            (transaction_id, receiving_branch_id, payout_branch_id, reason,
             requested_by_user_id)
        VALUES (t.transaction_id, d.receiving_branch_id, v_actor.branch_id,
                btrim(p_reason), v_actor.user_id)
        RETURNING authorization_id INTO v_id;
        RETURN v_id;
    END;
    $function$
"""

DECIDE = """
    CREATE FUNCTION public.finex_api_decide_payout_authorization(
        p_authorization_id integer, p_approve boolean, p_reason text
    ) RETURNS text
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    DECLARE
        v_manager public.users :=
            finex_private.lock_transfer_manager(VARIADIC '{}'::integer[]);
        a public.payout_authorizations;
        v_payable boolean;
        v_reason text := nullif(btrim(p_reason), '');
        v_now timestamptz;
    BEGIN
        -- The transfer and the branches never change, so they can be read before the locks.
        SELECT * INTO a FROM public.payout_authorizations
        WHERE authorization_id = p_authorization_id;
        IF NOT FOUND OR v_manager.branch_id NOT IN (a.receiving_branch_id, a.payout_branch_id)
        THEN
            RAISE EXCEPTION 'authorization_not_found' USING ERRCODE = 'FX404';
        END IF;
        IF v_manager.branch_id <> a.receiving_branch_id THEN
            RAISE EXCEPTION 'Only a manager of the receiving branch decides'
                USING ERRCODE = '42501';
        END IF;
        IF length(v_reason) NOT BETWEEN 5 AND 500 OR NOT coalesce(p_approve, false)
           AND v_reason IS NULL THEN
            RAISE EXCEPTION 'reason_required' USING ERRCODE = 'FX409';
        END IF;
        PERFORM 1 FROM public.transactions WHERE transaction_id = a.transaction_id FOR UPDATE;
        PERFORM 1 FROM public.transfer_details
        WHERE transaction_id = a.transaction_id FOR UPDATE;
        SELECT t.transaction_status = 'approved' AND d.payout_status = 'pending'
               AND d.receiving_branch_id = a.receiving_branch_id
        INTO v_payable
        FROM public.transactions t JOIN public.transfer_details d USING (transaction_id)
        WHERE t.transaction_id = a.transaction_id;
        PERFORM finex_private.close_stale_payout_authorizations(a.transaction_id);
        SELECT * INTO a FROM public.payout_authorizations
        WHERE authorization_id = p_authorization_id FOR UPDATE;
        IF a.status <> 'pending' THEN
            RAISE EXCEPTION 'already_decided' USING ERRCODE = 'FX409';
        END IF;

        IF NOT v_payable IS TRUE THEN
            UPDATE public.payout_authorizations SET status = 'invalid'
            WHERE authorization_id = p_authorization_id;
            RETURN 'invalid';
        END IF;
        IF p_approve THEN
            PERFORM 1 FROM public.payout_authorizations
            WHERE transaction_id = a.transaction_id AND status = 'approved';
            IF FOUND THEN
                RAISE EXCEPTION 'other_branch_approved' USING ERRCODE = 'FX409';
            END IF;
        END IF;
        v_now := clock_timestamp();
        UPDATE public.payout_authorizations
        SET status = CASE WHEN p_approve THEN 'approved' ELSE 'rejected' END,
            decided_by_user_id = v_manager.user_id, decided_at = v_now,
            decision_reason = v_reason,
            expires_at = CASE WHEN p_approve THEN v_now + interval '24 hours' END
        WHERE authorization_id = p_authorization_id;
        RETURN CASE WHEN p_approve THEN 'approved' ELSE 'rejected' END;
    END;
    $function$
"""

# No customer, no beneficiary, no amount: whoever may see those looks up the reference.
LIST = """
    CREATE FUNCTION public.finex_api_list_payout_authorizations(
        p_authorization_id integer, p_status text, p_skip integer, p_limit integer
    ) RETURNS TABLE (
        authorization_id integer, transaction_id integer, transfer_reference text,
        receiving_branch_id integer, receiving_branch_name text,
        payout_branch_id integer, payout_branch_name text, status text, reason text,
        requested_by_user_id integer, requested_by_name text, requested_at timestamptz,
        decided_by_user_id integer, decided_by_name text, decided_at timestamptz,
        decision_reason text, expires_at timestamptz, used_at timestamptz,
        payout_entry_id bigint
    )
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    #variable_conflict use_column
    DECLARE
        v_actor public.users;
    BEGIN
        SELECT * INTO v_actor FROM public.users u
        WHERE u.user_id = public.finex_verified_actor() AND u.is_active
          AND NOT u.must_change_password AND (u.role = 'manager' OR u.can_payout_transfers);
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Not authorized to read payout authorizations'
                USING ERRCODE = '42501';
        END IF;
        RETURN QUERY
        SELECT a.authorization_id, a.transaction_id, t.transfer_reference::text,
               a.receiving_branch_id, rb.branch_name::text,
               a.payout_branch_id, pb.branch_name::text, s.state, a.reason::text,
               a.requested_by_user_id, requester.full_name::text, a.requested_at,
               a.decided_by_user_id, decider.full_name::text, a.decided_at,
               a.decision_reason::text, a.expires_at, a.used_at, a.payout_entry_id
        FROM public.payout_authorizations a
        CROSS JOIN LATERAL (
            SELECT finex_private.payout_authorization_state(a) AS state) s
        JOIN public.transactions t ON t.transaction_id = a.transaction_id
        JOIN public.branches rb ON rb.branch_id = a.receiving_branch_id
        JOIN public.branches pb ON pb.branch_id = a.payout_branch_id
        JOIN public.users requester ON requester.user_id = a.requested_by_user_id
        LEFT JOIN public.users decider ON decider.user_id = a.decided_by_user_id
        WHERE (a.payout_branch_id = v_actor.branch_id
               OR a.receiving_branch_id = v_actor.branch_id AND v_actor.role = 'manager')
          AND (p_authorization_id IS NULL OR a.authorization_id = p_authorization_id)
          AND (p_status IS NULL OR s.state = p_status)
        ORDER BY a.authorization_id DESC
        OFFSET p_skip LIMIT p_limit;
    END;
    $function$
"""

PAYOUT = """
    CREATE OR REPLACE FUNCTION public.finex_api_payout_transfer(
        p_actor_id integer, p_transaction_id integer, p_cashbox_id integer
    ) RETURNS bigint
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
    AS $function$
    DECLARE
        v_actor public.users := finex_private.lock_payout_actor();
        d public.transfer_details;
        a public.payout_authorizations;
        v_state text;
    BEGIN
        IF p_actor_id IS DISTINCT FROM v_actor.user_id THEN
            RAISE EXCEPTION 'Unauthorized actor' USING ERRCODE = '42501';
        END IF;
        PERFORM 1 FROM public.transactions
        WHERE transaction_id = p_transaction_id FOR UPDATE;
        SELECT * INTO d FROM public.transfer_details
        WHERE transaction_id = p_transaction_id FOR UPDATE;
        IF FOUND AND d.receiving_branch_id IS NULL AND d.sending_branch_id = v_actor.branch_id
        THEN
            RAISE EXCEPTION 'no_receiving_branch' USING ERRCODE = 'FX409';
        END IF;
        IF d.receiving_branch_id IS DISTINCT FROM v_actor.branch_id THEN
            SELECT * INTO a FROM public.payout_authorizations
            WHERE transaction_id = p_transaction_id
              AND payout_branch_id = v_actor.branch_id
              AND receiving_branch_id = d.receiving_branch_id
            ORDER BY authorization_id DESC LIMIT 1 FOR UPDATE;
            IF FOUND THEN
                v_state := finex_private.payout_authorization_state(a);
            END IF;
            IF v_state IN ('used', 'expired', 'invalid') THEN
                RAISE EXCEPTION USING MESSAGE = 'authorization_' || v_state, ERRCODE = 'FX409';
            ELSIF v_state IS DISTINCT FROM 'approved' THEN
                -- The same answer for a transfer that does not exist.
                RAISE EXCEPTION 'authorization_required' USING ERRCODE = 'FX403';
            END IF;
        END IF;
        RETURN public.finex_payout_transfer_mc(p_transaction_id, p_cashbox_id, p_actor_id);
    END;
    $function$
"""

# Runs in every payout, also in one that does not come through the function above.
USE = """
    CREATE FUNCTION finex_private.use_payout_authorization() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    DECLARE
        v_state text;
    BEGIN
        IF NEW.payout_branch_id = OLD.receiving_branch_id
           AND NEW.receiving_branch_id = OLD.receiving_branch_id THEN
            RETURN NEW;
        END IF;
        UPDATE public.payout_authorizations a
        SET status = 'used', used_by_user_id = NEW.payout_user_id,
            used_at = clock_timestamp(),
            payout_entry_id = (
                SELECT entry_id FROM public.journal_entries
                WHERE entry_number = 'FINEX-TRANSFER-PAYOUT-' || NEW.transaction_id)
        WHERE a.transaction_id = NEW.transaction_id AND a.status = 'approved'
          AND a.payout_branch_id = NEW.payout_branch_id
          AND a.receiving_branch_id = OLD.receiving_branch_id
          AND NEW.receiving_branch_id = OLD.receiving_branch_id
          AND finex_private.payout_authorization_state(a) = 'approved';
        IF NOT FOUND THEN
            -- It may have ended while the payout waited for the cashbox.
            SELECT finex_private.payout_authorization_state(a) INTO v_state
            FROM public.payout_authorizations a
            WHERE a.transaction_id = NEW.transaction_id AND a.status = 'approved'
              AND a.payout_branch_id = NEW.payout_branch_id;
            IF v_state IN ('expired', 'invalid') THEN
                RAISE EXCEPTION USING MESSAGE = 'authorization_' || v_state, ERRCODE = 'FX409';
            END IF;
            RAISE EXCEPTION 'authorization_required' USING ERRCODE = 'FX403';
        END IF;
        RETURN NEW;
    END;
    $function$
"""

CLOSE = """
    CREATE FUNCTION finex_private.close_payout_authorizations() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    BEGIN
        UPDATE public.payout_authorizations SET status = 'invalid'
        WHERE transaction_id = NEW.transaction_id AND status IN ('pending', 'approved');
        RETURN NULL;
    END;
    $function$
"""

KEEP_RECEIVING_BRANCH = """
    CREATE FUNCTION finex_private.keep_receiving_branch() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp
    AS $function$
    BEGIN
        IF NEW.receiving_branch_id IS NOT DISTINCT FROM OLD.receiving_branch_id
           OR OLD.receiving_branch_id IS NULL AND (
               OLD.created_at = transaction_timestamp()
               -- The owner may enter a branch that is missing.
               OR current_user = (SELECT pg_get_userbyid(relowner) FROM pg_class
                                  WHERE oid = TG_RELID)) THEN
            RETURN NEW;
        END IF;
        RAISE EXCEPTION 'The receiving branch of a transfer is final' USING ERRCODE = '42501';
    END;
    $function$
"""

PREVIOUS_PAYOUT = """
CREATE OR REPLACE FUNCTION public.finex_api_payout_transfer(p_actor_id integer, p_transaction_id integer, p_cashbox_id integer)
 RETURNS bigint
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'public', 'pg_temp'
AS $function$
BEGIN
  IF p_actor_id IS NULL OR NOT EXISTS (
    SELECT 1 FROM public.users WHERE user_id=p_actor_id AND is_active
  ) THEN
    RAISE EXCEPTION 'Unauthorized actor' USING ERRCODE='42501';
  END IF;
  RETURN public.finex_payout_transfer_mc(p_transaction_id,p_cashbox_id,p_actor_id);
END $function$
"""

API_FUNCTIONS = (
    "finex_api_request_payout_authorization(text, text)",
    "finex_api_decide_payout_authorization(integer, boolean, text)",
    "finex_api_list_payout_authorizations(integer, text, integer, integer)",
)
TRANSFER_TRIGGERS = {
    "trg_keep_receiving_branch": """
        BEFORE UPDATE OF receiving_branch_id ON public.transfer_details
        FOR EACH ROW EXECUTE FUNCTION finex_private.keep_receiving_branch()""",
    # After trg_protect_transfer_payout, which checks the payout itself.
    "trg_use_payout_authorization": """
        BEFORE UPDATE ON public.transfer_details
        FOR EACH ROW WHEN (NEW.payout_status = 'paid' AND OLD.payout_status <> 'paid')
        EXECUTE FUNCTION finex_private.use_payout_authorization()""",
    "trg_close_payout_authorizations": """
        AFTER UPDATE ON public.transfer_details
        FOR EACH ROW WHEN (NEW.payout_status <> 'pending' AND OLD.payout_status = 'pending')
        EXECUTE FUNCTION finex_private.close_payout_authorizations()""",
}
TRANSACTION_TRIGGER = """
        AFTER UPDATE ON public.transactions
        FOR EACH ROW WHEN (
            OLD.transaction_status = 'approved' AND NEW.transaction_status <> 'approved')
        EXECUTE FUNCTION finex_private.close_payout_authorizations()"""


def _for_api_account(statement: str) -> None:
    op.execute(f"""
        DO $do$ BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finex_app') THEN
                {statement};
            END IF;
        END $do$
    """)


def upgrade() -> None:
    op.execute("""
        CREATE TABLE public.payout_authorizations (
            authorization_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            transaction_id integer NOT NULL
                REFERENCES public.transactions (transaction_id) ON DELETE RESTRICT,
            receiving_branch_id integer NOT NULL
                REFERENCES public.branches (branch_id) ON DELETE RESTRICT,
            payout_branch_id integer NOT NULL
                REFERENCES public.branches (branch_id) ON DELETE RESTRICT,
            reason varchar(500) NOT NULL,
            requested_by_user_id integer NOT NULL
                REFERENCES public.users (user_id) ON DELETE RESTRICT,
            requested_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            status varchar(16) NOT NULL DEFAULT 'pending' CHECK (status IN (
                'pending', 'approved', 'rejected', 'used', 'expired', 'invalid')),
            decided_by_user_id integer REFERENCES public.users (user_id) ON DELETE RESTRICT,
            decided_at timestamptz,
            decision_reason varchar(500),
            expires_at timestamptz,
            used_by_user_id integer REFERENCES public.users (user_id) ON DELETE RESTRICT,
            used_at timestamptz,
            payout_entry_id bigint
                REFERENCES public.journal_entries (entry_id) ON DELETE RESTRICT,
            CHECK (receiving_branch_id <> payout_branch_id),
            CHECK (CASE status WHEN 'pending' THEN num_nonnulls(
                                   decided_by_user_id, decided_at, expires_at) = 0
                               WHEN 'rejected' THEN num_nonnulls(
                                   decided_by_user_id, decided_at) = 2 AND expires_at IS NULL
                               WHEN 'invalid' THEN num_nonnulls(
                                   decided_by_user_id, decided_at, expires_at) IN (0, 3)
                               ELSE num_nonnulls(
                                   decided_by_user_id, decided_at, expires_at) = 3 END),
            CHECK (expires_at = decided_at + interval '24 hours'),
            CHECK (num_nonnulls(used_by_user_id, used_at, payout_entry_id)
                   = CASE status WHEN 'used' THEN 3 ELSE 0 END),
            CHECK (used_at < expires_at)
        )
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_payout_authorizations_open
            ON public.payout_authorizations (transaction_id, payout_branch_id)
            WHERE status IN ('pending', 'approved')
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_payout_authorizations_approved
            ON public.payout_authorizations (transaction_id) WHERE status = 'approved'
    """)
    for column in ("receiving_branch_id", "payout_branch_id"):
        op.execute(f"CREATE INDEX ix_payout_authorizations_{column}"
                   f" ON public.payout_authorizations ({column})")
    op.execute("""
        CREATE TABLE public.payout_authorization_events (
            event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            authorization_id integer NOT NULL
                REFERENCES public.payout_authorizations (authorization_id) ON DELETE RESTRICT,
            transaction_id integer NOT NULL,
            receiving_branch_id integer NOT NULL,
            payout_branch_id integer NOT NULL,
            requested_by_user_id integer NOT NULL,
            decided_by_user_id integer,
            actor_user_id integer,
            action varchar(16) NOT NULL,
            reason varchar(500),
            payout_entry_id bigint,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp()
        )
    """)
    op.execute("CREATE INDEX ix_payout_authorization_events_authorization_id"
               " ON public.payout_authorization_events (authorization_id)")
    for table in ("payout_authorizations", "payout_authorization_events"):
        op.execute(f"REVOKE ALL ON public.{table} FROM PUBLIC")
        _for_api_account(f"REVOKE ALL ON public.{table} FROM finex_app")

    for function in (STATE, GUARD, RECORD, KEEP_EVENTS, LOCK_ACTOR, CLOSE_STALE, REQUEST,
                     DECIDE, LIST, PAYOUT, USE, CLOSE, KEEP_RECEIVING_BRANCH):
        op.execute(function)
    op.execute("""
        CREATE TRIGGER trg_guard_payout_authorization
            BEFORE INSERT OR UPDATE OR DELETE ON public.payout_authorizations
            FOR EACH ROW EXECUTE FUNCTION finex_private.guard_payout_authorization()
    """)
    op.execute("""
        CREATE TRIGGER trg_record_payout_authorization
            AFTER INSERT OR UPDATE ON public.payout_authorizations
            FOR EACH ROW EXECUTE FUNCTION finex_private.record_payout_authorization()
    """)
    op.execute("""
        CREATE TRIGGER trg_keep_payout_authorizations
            BEFORE TRUNCATE ON public.payout_authorizations
            FOR EACH STATEMENT EXECUTE FUNCTION finex_private.guard_payout_authorization()
    """)
    op.execute("""
        CREATE TRIGGER trg_keep_payout_authorization_events
            BEFORE UPDATE OR DELETE OR TRUNCATE ON public.payout_authorization_events
            FOR EACH STATEMENT
            EXECUTE FUNCTION finex_private.keep_payout_authorization_events()
    """)
    for name, definition in TRANSFER_TRIGGERS.items():
        op.execute(f"CREATE TRIGGER {name} {definition}")
    op.execute(f"CREATE TRIGGER trg_close_payout_authorizations {TRANSACTION_TRIGGER}")

    op.execute("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA finex_private FROM PUBLIC")
    for signature in API_FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION public.{signature} FROM PUBLIC")
        _for_api_account(f"GRANT EXECUTE ON FUNCTION public.{signature} TO finex_app")
    op.execute("""
        DO $do$
        DECLARE v_count bigint;
        BEGIN
            SELECT count(*) INTO v_count FROM public.transfer_details
            WHERE payout_status = 'pending' AND receiving_branch_id IS NULL;
            IF v_count > 0 THEN
                RAISE WARNING '% unpaid transfers have no receiving branch and cannot be'
                    ' paid until one is entered', v_count;
            END IF;
        END $do$
    """)


def downgrade() -> None:
    op.execute("""
        DO $do$ BEGIN
            IF EXISTS (SELECT 1 FROM public.payout_authorizations) THEN
                RAISE EXCEPTION 'downgrade refused: it would delete payout authorizations';
            END IF;
        END $do$
    """)
    op.execute(PREVIOUS_PAYOUT)
    for name in TRANSFER_TRIGGERS:
        op.execute(f"DROP TRIGGER {name} ON public.transfer_details")
    op.execute("DROP TRIGGER trg_close_payout_authorizations ON public.transactions")
    for signature in API_FUNCTIONS:
        op.execute(f"DROP FUNCTION public.{signature}")
    for signature in (
        "use_payout_authorization()",
        "close_payout_authorizations()",
        "keep_receiving_branch()",
        "close_stale_payout_authorizations(integer)",
        "lock_payout_actor()",
        "payout_authorization_state(public.payout_authorizations)",
    ):
        op.execute(f"DROP FUNCTION finex_private.{signature}")
    op.execute("DROP TABLE public.payout_authorization_events")
    op.execute("DROP TABLE public.payout_authorizations")
    for name in ("guard_payout_authorization", "record_payout_authorization",
                 "keep_payout_authorization_events"):
        op.execute(f"DROP FUNCTION finex_private.{name}()")
