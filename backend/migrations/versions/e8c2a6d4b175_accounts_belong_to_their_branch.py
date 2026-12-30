"""Accounts are changed only within their branch

Until now guard_user_account() protected roles, permissions, wages, passwords and usernames.
Names, telephone, address, identity number and ID image needed no proof, and an actor of
another branch could still disable an employee or change permissions. Now:
- every change of public.users needs a verified actor of the branch that the account has
  before the change;
- an account is opened in another branch only while that has no active manager. The first
  employees of a new branch come this way, and the System Owner appoints one of them;
- can_manage_users comes to a branch only from its own managers, not with an account that
  someone of another branch opens or moves there;
- require_verified_actor() refuses user_* audit events and branch history about accounts of
  another branch.

No table, row, trigger, grant or role is changed, no System Owner function, and nothing
financial. Rows that exist are not checked. Reading is limited by the API, not here.

Downgrade restores the functions of d5b1f9c3a846 and c9e3f7b1d264.

Revision ID: e8c2a6d4b175
Revises: d5b1f9c3a846
Create Date: 2026-12-22
"""
from typing import Sequence, Union

from alembic import op


revision: str = "e8c2a6d4b175"
down_revision: Union[str, Sequence[str], None] = "d5b1f9c3a846"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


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

# Exactly the functions that d5b1f9c3a846 and c9e3f7b1d264 created.
PREVIOUS_GUARD_ACCOUNT = r"""
    CREATE OR REPLACE FUNCTION public.guard_user_account() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp
    AS $function$
    DECLARE
        v_new jsonb := to_jsonb(NEW);
        v_old jsonb := '{}';
        v_actor public.users;
        v_manager boolean;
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
        -- Who someone is, how they sign in and what they may do; not names and addresses.
        IF NOT EXISTS (
            SELECT 1 FROM jsonb_each(v_new) n
            WHERE (n.key IN ('user_id', 'username', 'branch_id', 'role', 'is_active', 'password_hash',
                             'must_change_password', 'hourly_wage_ils', 'created_by_user_id')
                   OR n.key LIKE 'can\_%')
              AND n.value IS DISTINCT FROM v_old -> n.key) THEN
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

        -- A new username locks its owner out, so it is given only within the branch, and
        -- to a manager only by a manager.
        IF NEW.username IS DISTINCT FROM OLD.username
           AND (v_actor.branch_id IS DISTINCT FROM OLD.branch_id
                OR (OLD.role = 'manager' AND NOT v_manager)) THEN
            RAISE EXCEPTION 'Accounts are renamed only within their branch'
                USING ERRCODE = '42501';
        END IF;
        v_grants := EXISTS (
            SELECT 1 FROM jsonb_each(v_new) n
            WHERE (n.key = 'role' OR n.key LIKE 'can\_%') AND n.value <> v_old -> n.key);
        v_password := (NEW.password_hash, NEW.must_change_password)
                      IS DISTINCT FROM (OLD.password_hash, OLD.must_change_password);
        IF (NEW.user_id, NEW.created_by_user_id)
               IS DISTINCT FROM (OLD.user_id, OLD.created_by_user_id)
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
        v_named integer := to_jsonb(NEW) ->> TG_ARGV[0];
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
        IF TG_TABLE_NAME <> 'user_branch_history' THEN
            NEW.created_at := transaction_timestamp();
        END IF;
        RETURN NEW;
    END;
    $function$
"""


def upgrade() -> None:
    op.execute(GUARD_ACCOUNT)
    op.execute(REQUIRE_VERIFIED_ACTOR)


def downgrade() -> None:
    op.execute(PREVIOUS_REQUIRE_VERIFIED_ACTOR)
    op.execute(PREVIOUS_GUARD_ACCOUNT)
