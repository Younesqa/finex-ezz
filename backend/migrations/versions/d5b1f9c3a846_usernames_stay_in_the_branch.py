"""Accounts are renamed only within their branch

c9e3f7b1d264 protected the usernames of managers against other branches, but not those of
employees. Now guard_user_account() refuses every new username whose verified actor is not
of the branch that the account has before the change. Nothing else changes: no table, row,
trigger, grant or role, and no System Owner function.

Downgrade restores the function of c9e3f7b1d264.

Revision ID: d5b1f9c3a846
Revises: c9e3f7b1d264
Create Date: 2026-12-22
"""
from typing import Sequence, Union

from alembic import op


revision: str = "d5b1f9c3a846"
down_revision: Union[str, Sequence[str], None] = "c9e3f7b1d264"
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

# Exactly the function that c9e3f7b1d264 created.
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

        -- Renaming a manager locks them out, so only their own branch does it.
        IF NEW.username <> OLD.username AND OLD.role = 'manager'
           AND NOT (v_manager AND v_actor.branch_id = OLD.branch_id) THEN
            RAISE EXCEPTION 'Only a manager of the branch can rename its manager'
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


def upgrade() -> None:
    op.execute(GUARD_ACCOUNT)


def downgrade() -> None:
    op.execute(PREVIOUS_GUARD_ACCOUNT)
