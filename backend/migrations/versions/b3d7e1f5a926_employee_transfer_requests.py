"""Employees change branch only by a request that the receiving manager approves

employee_transfer_requests keeps every request: who asked, from and to which branch, why,
who decided, when and how. The API account may only read it. It writes through
- finex_api_request_employee_transfer(): a manager asks for an employee of the own branch;
- finex_api_decide_employee_transfer(): a manager of the receiving branch, who did not ask,
  approves or rejects. An approval moves the employee, and writes the branch history and
  the audit events, in one transaction. A request that no longer fits is closed as invalid;
- finex_api_cancel_employee_transfer(): a manager of the sending branch takes it back.
The actor is finex_verified_actor(), never a parameter. A decided request is final, and no
request can be deleted, not even by the owner of the table.

Changed: guard_user_account() refuses every new branch_id from the API account, and
require_verified_actor() lets it write neither employee_transfer_* events nor branch
history, but for the first entry of an account that it opens.

No row that exists is changed, and nothing financial. The trigger that demands empty
cashboxes before a move works as before.

Lock order: users in the order of their ids, then the request, the branch, the cashboxes.

Downgrade restores the functions of e8c2a6d4b175. It is refused while there are requests.

Revision ID: b3d7e1f5a926
Revises: e8c2a6d4b175
Create Date: 2026-12-22
"""
from typing import Sequence, Union

from alembic import op


revision: str = "b3d7e1f5a926"
down_revision: Union[str, Sequence[str], None] = "e8c2a6d4b175"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


PROTECT = """
    CREATE FUNCTION finex_private.protect_employee_transfer() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp
    AS $function$
    DECLARE
        c_decision CONSTANT text[] := ARRAY['status', 'decided_by_user_id', 'decided_at'];
    BEGIN
        IF TG_OP = 'UPDATE' THEN
            IF OLD.status = 'pending' AND NEW.status <> 'pending'
               AND to_jsonb(NEW) - c_decision = to_jsonb(OLD) - c_decision THEN
                RETURN NEW;
            END IF;
        END IF;
        RAISE EXCEPTION 'Transfer requests are decided once and never deleted'
            USING ERRCODE = 'FX409';
    END;
    $function$
"""

# The acting manager, after the lock of all users that the decision depends on.
ACTING_MANAGER = """
    CREATE FUNCTION finex_private.lock_transfer_manager(VARIADIC p_others integer[])
    RETURNS public.users
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp
    AS $function$
    DECLARE
        v_actor integer := public.finex_verified_actor();
        v_manager public.users;
    BEGIN
        PERFORM 1 FROM public.users
        WHERE user_id = v_actor OR user_id = ANY (p_others)
        ORDER BY user_id FOR NO KEY UPDATE;
        SELECT * INTO v_manager FROM public.users
        WHERE user_id = v_actor AND role = 'manager' AND is_active
          AND NOT must_change_password;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Only an active manager can do this' USING ERRCODE = '42501';
        END IF;
        RETURN v_manager;
    END;
    $function$
"""

RECORD = """
    CREATE FUNCTION finex_private.record_employee_transfer(
        p_request_id integer, p_actor integer, p_ip_address text
    ) RETURNS void
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp
    AS $function$
    DECLARE
        r public.employee_transfer_requests;
        v_type text;
        v_branch integer;
    BEGIN
        SELECT * INTO r FROM public.employee_transfer_requests
        WHERE request_id = p_request_id;
        v_type := 'employee_transfer_' ||
                  CASE r.status WHEN 'pending' THEN 'requested' ELSE r.status END;
        -- The branch that the employee has now.
        v_branch := CASE r.status WHEN 'approved' THEN r.to_branch_id ELSE r.from_branch_id END;
        INSERT INTO public.user_audit_events
            (event_type, actor_user_id, target_user_id, branch_id, ip_address, changes)
        VALUES (v_type, p_actor, r.user_id, v_branch, p_ip_address, jsonb_build_object(
            'request_id', r.request_id,
            'branch_id', jsonb_build_object('old', r.from_branch_id, 'new', r.to_branch_id),
            'reason', r.reason, 'requested_by_user_id', r.requested_by_user_id,
            'decision', r.status));
        INSERT INTO public.auth_audit_events
            (event_type, actor_user_id, target_user_id, branch_id, ip_address)
        VALUES (v_type, p_actor, r.user_id, v_branch, p_ip_address);
    END;
    $function$
"""

CLOSE = """
    CREATE FUNCTION finex_private.close_employee_transfer(
        p_request_id integer, p_status text, p_actor integer, p_ip_address text
    ) RETURNS void
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp
    AS $function$
    BEGIN
        UPDATE public.employee_transfer_requests
        SET status = p_status, decided_by_user_id = p_actor, decided_at = clock_timestamp()
        WHERE request_id = p_request_id;
        PERFORM finex_private.record_employee_transfer(p_request_id, p_actor, p_ip_address);
    END;
    $function$
"""

# Whoever asks may know the password of the employee. So rights to manage something do not
# move along; the receiving manager can grant them.
MANAGES = """
    CREATE FUNCTION finex_private.manages_something(p_user public.users) RETURNS boolean
    LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, pg_temp
    AS $function$
        SELECT EXISTS (SELECT 1 FROM jsonb_each(to_jsonb(p_user)) p
                       WHERE p.key LIKE 'can#_manage#_%' ESCAPE '#' AND p.value = 'true')
    $function$
"""

REQUEST = """
    CREATE FUNCTION public.finex_api_request_employee_transfer(
        p_user_id integer, p_to_branch_id integer, p_reason text, p_ip_address text
    ) RETURNS integer
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    DECLARE
        v_manager public.users := finex_private.lock_transfer_manager(p_user_id);
        v_user public.users;
        v_request integer;
    BEGIN
        SELECT * INTO v_user FROM public.users WHERE user_id = p_user_id;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'No such employee' USING ERRCODE = 'FX404';
        END IF;
        IF v_user.branch_id <> v_manager.branch_id THEN
            RAISE EXCEPTION 'The employee belongs to another branch' USING ERRCODE = '42501';
        END IF;
        IF v_user.role <> 'employee' OR NOT v_user.is_active THEN
            RAISE EXCEPTION 'not_active_employee' USING ERRCODE = 'FX409';
        END IF;
        IF finex_private.manages_something(v_user) THEN
            RAISE EXCEPTION 'has_management_permissions' USING ERRCODE = 'FX409';
        END IF;
        IF p_reason IS NULL OR length(btrim(p_reason)) NOT BETWEEN 5 AND 500 THEN
            RAISE EXCEPTION 'reason_required' USING ERRCODE = 'FX409';
        END IF;
        PERFORM 1 FROM public.branches
        WHERE branch_id = p_to_branch_id AND branch_id <> v_user.branch_id AND is_active
        FOR SHARE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'destination_unavailable' USING ERRCODE = 'FX409';
        END IF;
        -- Left over if an administrator moved the employee in the database.
        SELECT request_id INTO v_request FROM public.employee_transfer_requests
        WHERE user_id = p_user_id AND status = 'pending' AND from_branch_id <> v_user.branch_id;
        IF FOUND THEN
            PERFORM finex_private.close_employee_transfer(
                v_request, 'invalid', v_manager.user_id, p_ip_address);
        END IF;
        PERFORM 1 FROM public.employee_transfer_requests
        WHERE user_id = p_user_id AND status = 'pending';
        IF FOUND THEN
            RAISE EXCEPTION 'already_requested' USING ERRCODE = 'FX409';
        END IF;
        INSERT INTO public.employee_transfer_requests
            (user_id, from_branch_id, to_branch_id, reason, requested_by_user_id)
        VALUES (p_user_id, v_user.branch_id, p_to_branch_id, btrim(p_reason),
                v_manager.user_id)
        RETURNING request_id INTO v_request;
        PERFORM finex_private.record_employee_transfer(
            v_request, v_manager.user_id, p_ip_address);
        RETURN v_request;
    END;
    $function$
"""

DECIDE = """
    CREATE FUNCTION public.finex_api_decide_employee_transfer(
        p_request_id integer, p_approve boolean, p_ip_address text
    ) RETURNS text
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    DECLARE
        r public.employee_transfer_requests;
        v_manager public.users;
        v_status text := 'rejected';
    BEGIN
        -- Who and which branches never change, so they can be read before the locks.
        SELECT * INTO r FROM public.employee_transfer_requests
        WHERE request_id = p_request_id;
        v_manager := finex_private.lock_transfer_manager(r.user_id, r.requested_by_user_id);
        IF r.request_id IS NULL THEN
            RAISE EXCEPTION 'No such request' USING ERRCODE = 'FX404';
        END IF;
        IF v_manager.branch_id <> r.to_branch_id OR v_manager.user_id = r.requested_by_user_id
        THEN
            RAISE EXCEPTION 'Only another manager, of the receiving branch, decides'
                USING ERRCODE = '42501';
        END IF;
        PERFORM 1 FROM public.employee_transfer_requests
        WHERE request_id = p_request_id AND status = 'pending' FOR UPDATE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'already_decided' USING ERRCODE = 'FX409';
        END IF;

        IF coalesce(p_approve, false) THEN
            PERFORM 1 FROM public.branches
            WHERE branch_id = r.to_branch_id AND is_active FOR SHARE;
            IF FOUND
               AND EXISTS (SELECT 1 FROM public.users u
                           WHERE u.user_id = r.user_id AND u.branch_id = r.from_branch_id
                             AND u.role = 'employee' AND u.is_active
                             AND NOT finex_private.manages_something(u))
               AND EXISTS (SELECT 1 FROM public.users m
                           WHERE m.user_id = r.requested_by_user_id AND m.role = 'manager'
                             AND m.is_active AND m.branch_id = r.from_branch_id) THEN
                v_status := 'approved';
                UPDATE public.users SET branch_id = r.to_branch_id WHERE user_id = r.user_id;
                INSERT INTO public.user_branch_history
                    (user_id, old_branch_id, new_branch_id, effective_at, changed_by_user_id)
                VALUES (r.user_id, r.from_branch_id, r.to_branch_id, clock_timestamp(),
                        v_manager.user_id);
            ELSE
                v_status := 'invalid';
            END IF;
        END IF;
        PERFORM finex_private.close_employee_transfer(
            p_request_id, v_status, v_manager.user_id, p_ip_address);
        RETURN v_status;
    END;
    $function$
"""

CANCEL = """
    CREATE FUNCTION public.finex_api_cancel_employee_transfer(
        p_request_id integer, p_ip_address text
    ) RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    DECLARE
        r public.employee_transfer_requests;
        v_manager public.users;
    BEGIN
        SELECT * INTO r FROM public.employee_transfer_requests
        WHERE request_id = p_request_id;
        v_manager := finex_private.lock_transfer_manager(r.user_id);
        IF r.request_id IS NULL THEN
            RAISE EXCEPTION 'No such request' USING ERRCODE = 'FX404';
        END IF;
        IF v_manager.branch_id <> r.from_branch_id THEN
            RAISE EXCEPTION 'Only the sending branch cancels' USING ERRCODE = '42501';
        END IF;
        PERFORM 1 FROM public.employee_transfer_requests
        WHERE request_id = p_request_id AND status = 'pending' FOR UPDATE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'already_decided' USING ERRCODE = 'FX409';
        END IF;
        PERFORM finex_private.close_employee_transfer(
            p_request_id, 'cancelled', v_manager.user_id, p_ip_address);
    END;
    $function$
"""

GUARD_ACCOUNT = r"""
    CREATE OR REPLACE FUNCTION public.guard_user_account() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp
    AS $function$
    DECLARE
        v_new jsonb := to_jsonb(NEW);
        v_old jsonb := '{}';
        v_actor public.users;
        v_manager boolean;
        v_foreign boolean;
        v_grants boolean;
        v_password boolean;
    BEGIN
        
        IF current_user = (SELECT pg_get_userbyid(relowner) FROM pg_class
                           WHERE oid = TG_RELID) THEN
            RETURN NEW;
        END IF;

        IF TG_OP = 'UPDATE' THEN
            v_old := to_jsonb(OLD);
        END IF;
        IF v_new = v_old THEN
            RETURN NEW;
        END IF;
        -- Locked, so that nobody removes the actor's own rights before the commit.
        SELECT * INTO v_actor FROM public.users
        WHERE user_id = public.finex_verified_actor() AND is_active
        FOR NO KEY UPDATE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Changing an account needs a verified actor' USING ERRCODE = '42501';
        END IF;
        v_manager := v_actor.role = 'manager';

        IF TG_OP = 'UPDATE' THEN
            -- The forced change of one's own password, and nothing else.
            IF v_actor.user_id = OLD.user_id AND OLD.must_change_password
               AND NOT NEW.must_change_password
               AND v_new - ARRAY['password_hash', 'must_change_password']
                   = v_old - ARRAY['password_hash', 'must_change_password'] THEN
                RETURN NEW;
            END IF;
        END IF;
        IF v_actor.must_change_password OR NOT (v_manager OR v_actor.can_manage_users) THEN
            RAISE EXCEPTION 'The actor may not manage accounts' USING ERRCODE = '42501';
        END IF;

        -- Accounts are changed only in the branch that they have before the change. Others
        -- may open one in a branch without an active manager, as its first employees.
        IF TG_OP = 'UPDATE' THEN
            v_foreign := v_actor.branch_id IS DISTINCT FROM OLD.branch_id;
        ELSE
            v_foreign := v_actor.branch_id IS DISTINCT FROM NEW.branch_id AND EXISTS (
                SELECT 1 FROM public.users m
                WHERE m.branch_id = NEW.branch_id AND m.role = 'manager' AND m.is_active);
        END IF;
        IF v_foreign THEN
            RAISE EXCEPTION 'The account belongs to another branch' USING ERRCODE = '42501';
        END IF;

        -- Only the approval of a transfer request moves someone, never the API account.
        IF NEW.branch_id::text <> v_old ->> 'branch_id' THEN
            RAISE EXCEPTION 'A new branch needs an approved transfer request'
                USING ERRCODE = '42501';
        END IF;

        -- Whoever opens an account in another branch knows its password. So it does not get
        -- the right to manage the accounts there.
        IF NEW.can_manage_users AND v_actor.branch_id IS DISTINCT FROM NEW.branch_id THEN
            RAISE EXCEPTION 'Only a manager of the branch can let someone manage its accounts'
                USING ERRCODE = '42501';
        END IF;

        -- Managers are added only by a manager of the same branch.
        IF NEW.role = 'manager' AND (NEW.role, NEW.branch_id, NEW.is_active) IS DISTINCT FROM
               (v_old ->> 'role', (v_old ->> 'branch_id')::integer,
                (v_old ->> 'is_active')::boolean)
           AND (NEW.is_active OR v_old ->> 'role' IS DISTINCT FROM 'manager')
           AND NOT (v_manager AND v_actor.branch_id = NEW.branch_id) THEN
            RAISE EXCEPTION 'Only a manager of the branch can add a manager to it'
                USING ERRCODE = '42501';
        END IF;

        -- Managers are demoted, disabled and moved only by another manager of their
        -- branch. That one is active and locked, so the branch always keeps a manager.
        IF TG_OP = 'UPDATE' THEN
            IF OLD.role = 'manager'
               AND (NEW.role, NEW.branch_id, NEW.is_active)
                   IS DISTINCT FROM (OLD.role, OLD.branch_id, OLD.is_active)
               AND NOT (v_manager AND v_actor.branch_id = OLD.branch_id
                        AND v_actor.user_id <> OLD.user_id) THEN
                RAISE EXCEPTION 'Only another manager of the branch can remove its manager'
                    USING ERRCODE = '42501';
            END IF;
        END IF;

        IF TG_OP = 'INSERT' THEN
            -- Permissions of one's own can be passed on. The other two are the default.
            v_grants := EXISTS (
                SELECT 1 FROM jsonb_each(v_new) n
                WHERE n.key LIKE 'can\_%' AND n.value = 'true'
                  AND n.key NOT IN ('can_issue_transfers', 'can_payout_transfers')
                  AND to_jsonb(v_actor) -> n.key <> 'true');
            IF NEW.created_by_user_id IS DISTINCT FROM v_actor.user_id
               OR (v_grants AND NOT v_manager)
               OR (coalesce(NEW.hourly_wage_ils, 0) <> 0
                   AND NOT (v_manager AND v_actor.branch_id = NEW.branch_id)) THEN
                RAISE EXCEPTION 'The actor may not open this account' USING ERRCODE = '42501';
            END IF;
            RETURN NEW;
        END IF;

        v_grants := EXISTS (
            SELECT 1 FROM jsonb_each(v_new) n
            WHERE (n.key = 'role' OR n.key LIKE 'can\_%') AND n.value <> v_old -> n.key);
        v_password := (NEW.password_hash, NEW.must_change_password)
                      IS DISTINCT FROM (OLD.password_hash, OLD.must_change_password);
        IF (NEW.user_id, NEW.created_by_user_id, NEW.created_at)
               IS DISTINCT FROM (OLD.user_id, OLD.created_by_user_id, OLD.created_at)
           OR ((v_grants OR OLD.role = 'manager') AND NOT v_manager)
           OR ((v_password OR NEW.hourly_wage_ils IS DISTINCT FROM OLD.hourly_wage_ils)
               AND NOT (v_manager AND v_actor.branch_id = OLD.branch_id
                        AND v_actor.user_id <> OLD.user_id))
           OR (v_password AND NOT NEW.must_change_password) THEN
            RAISE EXCEPTION 'The actor may not change this account' USING ERRCODE = '42501';
        END IF;
        RETURN NEW;
    END;
    $function$
"""

REQUIRE_VERIFIED_ACTOR = r"""
    CREATE OR REPLACE FUNCTION public.require_verified_actor() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp
    AS $function$
    DECLARE
        v_row jsonb := to_jsonb(NEW);
        v_named integer := v_row ->> TG_ARGV[0];
        v_verified integer := public.finex_verified_actor();
    BEGIN
        
        IF current_user = (SELECT pg_get_userbyid(relowner) FROM pg_class
                           WHERE oid = TG_RELID) THEN
            RETURN NEW;
        END IF;

        -- Sign-ins and requests of signed-out users have no actor. The API proves those with
        -- its own proof, for user 0, so that nobody else can fake failed sign-ins.
        IF v_verified IS NULL OR v_named <> v_verified
           OR v_named IS NULL AND TG_TABLE_NAME <> 'auth_audit_events' THEN
            RAISE EXCEPTION 'The named actor is not the verified one' USING ERRCODE = '42501';
        END IF;
        IF v_row ->> 'event_type' ~ '^employee_transfer_'
           OR TG_TABLE_NAME = 'user_audit_events'
              AND v_row ->> 'event_type' ~ '^attendance_(hours|time)_' THEN
            RAISE EXCEPTION 'Only the review functions write this event'
                USING ERRCODE = '42501';
        END IF;
        -- The records of an account are written like the account: within its branch, or by
        -- whoever opened it in another one.
        IF v_row ->> 'event_type' LIKE 'user\_%' THEN
            PERFORM 1 FROM public.users a, public.users t
            WHERE a.user_id = v_verified
              AND t.user_id = (v_row ->> 'target_user_id')::integer
              AND (a.branch_id = t.branch_id
                   OR (t.created_by_user_id = a.user_id
                       AND v_row ->> 'event_type' = 'user_created'));
            IF NOT FOUND THEN
                RAISE EXCEPTION 'The account belongs to another branch' USING ERRCODE = '42501';
            END IF;
        END IF;
        -- The first entry of a new account. The approval of a transfer writes all others.
        IF TG_TABLE_NAME = 'user_branch_history' THEN
            PERFORM 1 FROM public.users t
            WHERE t.user_id = (v_row ->> 'user_id')::integer
              AND t.created_by_user_id = v_verified
              AND t.branch_id = (v_row ->> 'new_branch_id')::integer
              AND v_row ->> 'old_branch_id' IS NULL
              AND NOT EXISTS (SELECT 1 FROM public.user_branch_history h
                              WHERE h.user_id = t.user_id);
            IF NOT FOUND THEN
                RAISE EXCEPTION 'A new branch needs an approved transfer request'
                    USING ERRCODE = '42501';
            END IF;
        END IF;
        IF TG_TABLE_NAME <> 'user_branch_history' THEN
            NEW.created_at := transaction_timestamp();
        END IF;
        RETURN NEW;
    END;
    $function$
"""

# Exactly the functions that e8c2a6d4b175 created.
PREVIOUS_GUARD_ACCOUNT = r"""
    CREATE OR REPLACE FUNCTION public.guard_user_account() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp
    AS $function$
    DECLARE
        v_new jsonb := to_jsonb(NEW);
        v_old jsonb := '{}';
        v_actor public.users;
        v_manager boolean;
        v_foreign boolean;
        v_grants boolean;
        v_password boolean;
    BEGIN
        
        IF current_user = (SELECT pg_get_userbyid(relowner) FROM pg_class
                           WHERE oid = TG_RELID) THEN
            RETURN NEW;
        END IF;

        IF TG_OP = 'UPDATE' THEN
            v_old := to_jsonb(OLD);
        END IF;
        IF v_new = v_old THEN
            RETURN NEW;
        END IF;
        -- Locked, so that nobody removes the actor's own rights before the commit.
        SELECT * INTO v_actor FROM public.users
        WHERE user_id = public.finex_verified_actor() AND is_active
        FOR NO KEY UPDATE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Changing an account needs a verified actor' USING ERRCODE = '42501';
        END IF;
        v_manager := v_actor.role = 'manager';

        IF TG_OP = 'UPDATE' THEN
            -- The forced change of one's own password, and nothing else.
            IF v_actor.user_id = OLD.user_id AND OLD.must_change_password
               AND NOT NEW.must_change_password
               AND v_new - ARRAY['password_hash', 'must_change_password']
                   = v_old - ARRAY['password_hash', 'must_change_password'] THEN
                RETURN NEW;
            END IF;
        END IF;
        IF v_actor.must_change_password OR NOT (v_manager OR v_actor.can_manage_users) THEN
            RAISE EXCEPTION 'The actor may not manage accounts' USING ERRCODE = '42501';
        END IF;

        -- Accounts are changed only in the branch that they have before the change. Others
        -- may open one in a branch without an active manager, as its first employees.
        IF TG_OP = 'UPDATE' THEN
            v_foreign := v_actor.branch_id IS DISTINCT FROM OLD.branch_id;
        ELSE
            v_foreign := v_actor.branch_id IS DISTINCT FROM NEW.branch_id AND EXISTS (
                SELECT 1 FROM public.users m
                WHERE m.branch_id = NEW.branch_id AND m.role = 'manager' AND m.is_active);
        END IF;
        IF v_foreign THEN
            RAISE EXCEPTION 'The account belongs to another branch' USING ERRCODE = '42501';
        END IF;

        -- Whoever sends an account to another branch may know its password. So it does not
        -- bring the right to manage the accounts there.
        IF NEW.can_manage_users AND v_actor.branch_id IS DISTINCT FROM NEW.branch_id THEN
            RAISE EXCEPTION 'Only a manager of the branch can let someone manage its accounts'
                USING ERRCODE = '42501';
        END IF;

        -- Managers are added only by a manager of the same branch.
        IF NEW.role = 'manager' AND (NEW.role, NEW.branch_id, NEW.is_active) IS DISTINCT FROM
               (v_old ->> 'role', (v_old ->> 'branch_id')::integer,
                (v_old ->> 'is_active')::boolean)
           AND (NEW.is_active OR v_old ->> 'role' IS DISTINCT FROM 'manager')
           AND NOT (v_manager AND v_actor.branch_id = NEW.branch_id) THEN
            RAISE EXCEPTION 'Only a manager of the branch can add a manager to it'
                USING ERRCODE = '42501';
        END IF;

        -- Managers are demoted, disabled and moved only by another manager of their
        -- branch. That one is active and locked, so the branch always keeps a manager.
        IF TG_OP = 'UPDATE' THEN
            IF OLD.role = 'manager'
               AND (NEW.role, NEW.branch_id, NEW.is_active)
                   IS DISTINCT FROM (OLD.role, OLD.branch_id, OLD.is_active)
               AND NOT (v_manager AND v_actor.branch_id = OLD.branch_id
                        AND v_actor.user_id <> OLD.user_id) THEN
                RAISE EXCEPTION 'Only another manager of the branch can remove its manager'
                    USING ERRCODE = '42501';
            END IF;
        END IF;

        IF TG_OP = 'INSERT' THEN
            -- Permissions of one's own can be passed on. The other two are the default.
            v_grants := EXISTS (
                SELECT 1 FROM jsonb_each(v_new) n
                WHERE n.key LIKE 'can\_%' AND n.value = 'true'
                  AND n.key NOT IN ('can_issue_transfers', 'can_payout_transfers')
                  AND to_jsonb(v_actor) -> n.key <> 'true');
            IF NEW.created_by_user_id IS DISTINCT FROM v_actor.user_id
               OR (v_grants AND NOT v_manager)
               OR (coalesce(NEW.hourly_wage_ils, 0) <> 0
                   AND NOT (v_manager AND v_actor.branch_id = NEW.branch_id)) THEN
                RAISE EXCEPTION 'The actor may not open this account' USING ERRCODE = '42501';
            END IF;
            RETURN NEW;
        END IF;

        v_grants := EXISTS (
            SELECT 1 FROM jsonb_each(v_new) n
            WHERE (n.key = 'role' OR n.key LIKE 'can\_%') AND n.value <> v_old -> n.key);
        v_password := (NEW.password_hash, NEW.must_change_password)
                      IS DISTINCT FROM (OLD.password_hash, OLD.must_change_password);
        IF (NEW.user_id, NEW.created_by_user_id, NEW.created_at)
               IS DISTINCT FROM (OLD.user_id, OLD.created_by_user_id, OLD.created_at)
           OR ((v_grants OR OLD.role = 'manager') AND NOT v_manager)
           OR (NEW.branch_id <> OLD.branch_id
               AND (v_actor.branch_id <> OLD.branch_id OR v_actor.user_id = OLD.user_id))
           OR ((v_password OR NEW.hourly_wage_ils IS DISTINCT FROM OLD.hourly_wage_ils)
               AND NOT (v_manager AND v_actor.branch_id = OLD.branch_id
                        AND v_actor.user_id <> OLD.user_id))
           OR (v_password AND NOT NEW.must_change_password) THEN
            RAISE EXCEPTION 'The actor may not change this account' USING ERRCODE = '42501';
        END IF;
        RETURN NEW;
    END;
    $function$
"""

PREVIOUS_REQUIRE_VERIFIED_ACTOR = r"""
    CREATE OR REPLACE FUNCTION public.require_verified_actor() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp
    AS $function$
    DECLARE
        v_row jsonb := to_jsonb(NEW);
        v_named integer := v_row ->> TG_ARGV[0];
        v_verified integer := public.finex_verified_actor();
    BEGIN
        
        IF current_user = (SELECT pg_get_userbyid(relowner) FROM pg_class
                           WHERE oid = TG_RELID) THEN
            RETURN NEW;
        END IF;

        -- Sign-ins and requests of signed-out users have no actor. The API proves those with
        -- its own proof, for user 0, so that nobody else can fake failed sign-ins.
        IF v_verified IS NULL OR v_named <> v_verified
           OR v_named IS NULL AND TG_TABLE_NAME <> 'auth_audit_events' THEN
            RAISE EXCEPTION 'The named actor is not the verified one' USING ERRCODE = '42501';
        END IF;
        IF TG_TABLE_NAME = 'user_audit_events' THEN
            IF NEW.event_type ~ '^attendance_(hours|time)_' THEN
                RAISE EXCEPTION 'Only the review functions write this event'
                    USING ERRCODE = '42501';
            END IF;
        END IF;
        -- The records of an account are written like the account: within its branch, or by
        -- whoever opened it in another one. The service writes them before a move.
        IF TG_TABLE_NAME = 'user_branch_history' OR v_row ->> 'event_type' LIKE 'user\_%' THEN
            PERFORM 1 FROM public.users a, public.users t
            WHERE a.user_id = v_verified
              AND t.user_id = coalesce(v_row ->> 'target_user_id', v_row ->> 'user_id')::integer
              AND (a.branch_id = t.branch_id
                   OR (t.created_by_user_id = a.user_id
                       AND (v_row ->> 'event_type' = 'user_created'
                            OR TG_TABLE_NAME = 'user_branch_history'
                               AND v_row ->> 'old_branch_id' IS NULL)));
            IF NOT FOUND THEN
                RAISE EXCEPTION 'The account belongs to another branch' USING ERRCODE = '42501';
            END IF;
        END IF;
        IF TG_TABLE_NAME <> 'user_branch_history' THEN
            NEW.created_at := transaction_timestamp();
        END IF;
        RETURN NEW;
    END;
    $function$
"""

API_FUNCTIONS = (
    "finex_api_request_employee_transfer(integer, integer, text, text)",
    "finex_api_decide_employee_transfer(integer, boolean, text)",
    "finex_api_cancel_employee_transfer(integer, text)",
)
PRIVATE_FUNCTIONS = (
    "manages_something(public.users)",
    "close_employee_transfer(integer, text, integer, text)",
    "record_employee_transfer(integer, integer, text)",
    "lock_transfer_manager(integer[])",
    "protect_employee_transfer()",
)


def _for_api_account(statement: str) -> None:
    """A database without the role finex_app has no API account to grant to."""
    op.execute(f"""
        DO $do$ BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finex_app') THEN
                {statement};
            END IF;
        END $do$
    """)


def upgrade() -> None:
    op.execute("""
        CREATE TABLE public.employee_transfer_requests (
            request_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            user_id integer NOT NULL REFERENCES public.users (user_id) ON DELETE RESTRICT,
            from_branch_id integer NOT NULL
                REFERENCES public.branches (branch_id) ON DELETE RESTRICT,
            to_branch_id integer NOT NULL
                REFERENCES public.branches (branch_id) ON DELETE RESTRICT,
            reason varchar(500) NOT NULL,
            requested_by_user_id integer NOT NULL
                REFERENCES public.users (user_id) ON DELETE RESTRICT,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            status varchar(16) NOT NULL DEFAULT 'pending' CHECK (
                status IN ('pending', 'approved', 'rejected', 'cancelled', 'invalid')),
            decided_by_user_id integer REFERENCES public.users (user_id) ON DELETE RESTRICT,
            decided_at timestamptz,
            CHECK (from_branch_id <> to_branch_id),
            CHECK (num_nonnulls(decided_by_user_id, decided_at)
                   = CASE status WHEN 'pending' THEN 0 ELSE 2 END)
        )
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_employee_transfer_pending
            ON public.employee_transfer_requests (user_id) WHERE status = 'pending'
    """)
    for column in ("from_branch_id", "to_branch_id"):
        op.execute(f"CREATE INDEX ix_employee_transfer_requests_{column}"
                   f" ON public.employee_transfer_requests ({column})")
    op.execute("REVOKE ALL ON public.employee_transfer_requests FROM PUBLIC")
    _for_api_account("GRANT SELECT ON public.employee_transfer_requests TO finex_app")

    for function in (PROTECT, ACTING_MANAGER, RECORD, CLOSE, MANAGES, REQUEST, DECIDE,
                     CANCEL, GUARD_ACCOUNT, REQUIRE_VERIFIED_ACTOR):
        op.execute(function)
    op.execute("""
        CREATE TRIGGER trg_protect_employee_transfer
            BEFORE UPDATE OR DELETE ON public.employee_transfer_requests
            FOR EACH ROW EXECUTE FUNCTION finex_private.protect_employee_transfer()
    """)
    op.execute("""
        CREATE TRIGGER trg_keep_employee_transfers
            BEFORE TRUNCATE ON public.employee_transfer_requests
            FOR EACH STATEMENT EXECUTE FUNCTION finex_private.protect_employee_transfer()
    """)
    op.execute("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA finex_private FROM PUBLIC")
    for signature in API_FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION public.{signature} FROM PUBLIC")
        _for_api_account(f"GRANT EXECUTE ON FUNCTION public.{signature} TO finex_app")


def downgrade() -> None:
    op.execute("""
        DO $do$ BEGIN
            IF EXISTS (SELECT 1 FROM public.employee_transfer_requests) THEN
                RAISE EXCEPTION 'downgrade refused: it would delete transfer requests';
            END IF;
        END $do$
    """)
    op.execute(PREVIOUS_REQUIRE_VERIFIED_ACTOR)
    op.execute(PREVIOUS_GUARD_ACCOUNT)
    for signature in API_FUNCTIONS:
        op.execute(f"DROP FUNCTION public.{signature}")
    op.execute("DROP TABLE public.employee_transfer_requests")
    for signature in PRIVATE_FUNCTIONS:
        op.execute(f"DROP FUNCTION finex_private.{signature}")
