"""System Owner, protected usernames and genuine records of failed sign-ins

System Owner. The only manager of a branch who forgot the password, and a branch without a
manager, need someone above the branches. That is a person with an own PostgreSQL login in
the role finex_system_owner (database/finex_system_owner.sql), which is not an account of
the application. The role may execute two functions and nothing else:
- finex_owner_recover_manager() gives an active manager a new temporary password;
- finex_owner_appoint_first_manager() makes an active employee of a branch without an active
  manager its manager. It also gives a new temporary password, because whoever opened the
  account knows the old one.
Both take the hash of a password made by app/system_owner.py, demand its change, end all
sessions, and write finex_private.system_owner_events in the same transaction. The author
is session_user, never a parameter. Those events hold no password and no hash, and not even
the owner of the table can change or delete them.

Changed: guard_user_account() protects usernames like roles, and only a manager of the branch
renames its manager. require_verified_actor() demands a proof also for the events without
an actor in auth_audit_events, which the limit of failed sign-ins counts.

This migration creates no role and grants to finex_system_owner only if it exists. No table,
column, constraint or row that exists is changed, and no financial object.

Lock order: the user, then the branch, sessions, refresh tokens.

Downgrade restores both functions of a4d7c2e8f135 and drops the new objects. It is refused
while there are System Owner events.

Revision ID: c9e3f7b1d264
Revises: a4d7c2e8f135
Create Date: 2026-12-22
"""
from typing import Sequence, Union

from alembic import op


revision: str = "c9e3f7b1d264"
down_revision: Union[str, Sequence[str], None] = "a4d7c2e8f135"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Checks the caller and the arguments that both functions have, and locks the account.
BEGIN = r"""
    CREATE FUNCTION finex_private.begin_owner_action(
        p_user_id integer, p_username text, p_reason text, p_password_hash text
    ) RETURNS public.users
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    DECLARE
        v_user public.users;
    BEGIN
        -- A login of its own: neither the API account nor a superuser, who is a member of
        -- every role.
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finex_system_owner'
                       AND pg_has_role(session_user, oid, 'MEMBER'))
           OR EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finex_app'
                      AND pg_has_role(session_user, oid, 'MEMBER')) THEN
            RAISE EXCEPTION 'Only a System Owner can do this' USING ERRCODE = '42501';
        END IF;
        IF length(regexp_replace(coalesce(p_reason, ''), '\s', '', 'g')) < 5
           OR length(p_reason) > 500 THEN
            RAISE EXCEPTION 'A reason of 5 to 500 characters is required'
                USING ERRCODE = 'FX409';
        END IF;
        IF p_password_hash IS NULL
           OR p_password_hash !~ '^\$argon2id\$v=[0-9]+\$m=[0-9]+,t=[0-9]+,p=[0-9]+\$'
           OR length(p_password_hash) > 255 THEN
            RAISE EXCEPTION 'The password must be given as an Argon2id hash'
                USING ERRCODE = 'FX409';
        END IF;
        SELECT * INTO v_user FROM public.users
        WHERE user_id = p_user_id AND username = p_username
        FOR NO KEY UPDATE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'No account has this number and this username'
                USING ERRCODE = 'FX409';
        END IF;
        IF NOT v_user.is_active THEN
            RAISE EXCEPTION 'The account is not active' USING ERRCODE = 'FX409';
        END IF;
        RETURN v_user;
    END;
    $function$
"""

FINISH = """
    CREATE FUNCTION finex_private.finish_owner_action(
        p_action text, p_user public.users, p_reason text
    ) RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    BEGIN
        PERFORM 1 FROM public.auth_sessions WHERE user_id = p_user.user_id
        ORDER BY session_id FOR UPDATE;
        UPDATE public.auth_sessions SET revoked_at = clock_timestamp()
        WHERE user_id = p_user.user_id AND revoked_at IS NULL;
        UPDATE public.auth_refresh_tokens SET revoked_at = clock_timestamp()
        WHERE user_id = p_user.user_id AND revoked_at IS NULL;
        INSERT INTO finex_private.system_owner_events
            (action, system_owner, client_address, target_user_id, branch_id, reason)
        VALUES (p_action, session_user, inet_client_addr(), p_user.user_id,
                p_user.branch_id, btrim(p_reason));
    END;
    $function$
"""

RECOVER = """
    CREATE FUNCTION public.finex_owner_recover_manager(
        p_user_id integer, p_username text, p_reason text, p_password_hash text
    ) RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    DECLARE
        v_user public.users := finex_private.begin_owner_action(
            p_user_id, p_username, p_reason, p_password_hash);
    BEGIN
        IF v_user.role <> 'manager' THEN
            RAISE EXCEPTION 'The account is not a manager' USING ERRCODE = 'FX409';
        END IF;
        UPDATE public.users SET password_hash = p_password_hash, must_change_password = true
        WHERE user_id = v_user.user_id;
        PERFORM finex_private.finish_owner_action('manager_recovered', v_user, p_reason);
    END;
    $function$
"""

APPOINT = """
    CREATE FUNCTION public.finex_owner_appoint_first_manager(
        p_user_id integer, p_username text, p_branch_id integer, p_reason text,
        p_password_hash text
    ) RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    DECLARE
        v_user public.users := finex_private.begin_owner_action(
            p_user_id, p_username, p_reason, p_password_hash);
    BEGIN
        -- One appointment per branch at a time. The next query sees what the last one left.
        PERFORM 1 FROM public.branches WHERE branch_id = p_branch_id AND is_active
        FOR NO KEY UPDATE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'The branch does not exist or is not active'
                USING ERRCODE = 'FX409';
        END IF;
        PERFORM 1 FROM public.users
        WHERE branch_id = p_branch_id AND role = 'manager' AND is_active;
        IF FOUND THEN
            RAISE EXCEPTION 'The branch already has an active manager' USING ERRCODE = 'FX409';
        END IF;
        IF v_user.role <> 'employee' OR v_user.branch_id <> p_branch_id THEN
            RAISE EXCEPTION 'Only an employee of the branch can become its manager'
                USING ERRCODE = 'FX409';
        END IF;
        UPDATE public.users
        SET role = 'manager', password_hash = p_password_hash, must_change_password = true
        WHERE user_id = v_user.user_id;
        PERFORM finex_private.finish_owner_action('first_manager_appointed', v_user, p_reason);
    END;
    $function$
"""

REQUIRE_VERIFIED_ACTOR = r"""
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

# Exactly the functions that f2b8d4c6e913 and a4d7c2e8f135 created.
PREVIOUS_REQUIRE_VERIFIED_ACTOR = r"""
    CREATE OR REPLACE FUNCTION public.require_verified_actor() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp
    AS $function$
    DECLARE
        v_named integer := to_jsonb(NEW) ->> TG_ARGV[0];
    BEGIN
        
        IF current_user = (SELECT pg_get_userbyid(relowner) FROM pg_class
                           WHERE oid = TG_RELID) THEN
            RETURN NEW;
        END IF;

        -- Only sign-ins and requests of signed-out users have no actor.
        IF v_named IS NULL AND TG_TABLE_NAME <> 'auth_audit_events'
           OR v_named <> coalesce(public.finex_verified_actor(), 0) THEN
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
        -- Who someone is and what they may do. Names and addresses are not protected here.
        IF NOT EXISTS (
            SELECT 1 FROM jsonb_each(v_new) n
            WHERE (n.key IN ('user_id', 'branch_id', 'role', 'is_active', 'password_hash',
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

OWNER_FUNCTIONS = (
    "finex_owner_recover_manager(integer, text, text, text)",
    "finex_owner_appoint_first_manager(integer, text, integer, text, text)",
)


def upgrade() -> None:
    op.execute(REQUIRE_VERIFIED_ACTOR)
    op.execute(GUARD_ACCOUNT)

    op.execute("""
        CREATE TABLE finex_private.system_owner_events (
            event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            action varchar(48) NOT NULL
                CHECK (action IN ('manager_recovered', 'first_manager_appointed')),
            system_owner name NOT NULL,
            client_address inet,
            target_user_id integer NOT NULL
                REFERENCES public.users (user_id) ON DELETE RESTRICT,
            branch_id integer NOT NULL
                REFERENCES public.branches (branch_id) ON DELETE RESTRICT,
            reason varchar(500) NOT NULL,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp()
        )
    """)
    op.execute("REVOKE ALL ON finex_private.system_owner_events FROM PUBLIC")
    op.execute("""
        CREATE FUNCTION finex_private.protect_owner_event() RETURNS trigger
        LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp
        AS $function$
        BEGIN
            RAISE EXCEPTION 'System Owner events cannot be changed or deleted'
                USING ERRCODE = 'FX409';
        END;
        $function$
    """)
    op.execute("""
        CREATE TRIGGER trg_protect_owner_event
            BEFORE UPDATE OR DELETE OR TRUNCATE ON finex_private.system_owner_events
            FOR EACH STATEMENT EXECUTE FUNCTION finex_private.protect_owner_event()
    """)
    for function in (BEGIN, FINISH, RECOVER, APPOINT):
        op.execute(function)
    op.execute("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA finex_private FROM PUBLIC")
    for signature in OWNER_FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION public.{signature} FROM PUBLIC")
        op.execute(f"""
            DO $do$ BEGIN
                IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finex_system_owner') THEN
                    GRANT EXECUTE ON FUNCTION public.{signature} TO finex_system_owner;
                END IF;
            END $do$
        """)


def downgrade() -> None:
    op.execute("""
        DO $do$ BEGIN
            IF EXISTS (SELECT 1 FROM finex_private.system_owner_events) THEN
                RAISE EXCEPTION 'downgrade refused: it would delete System Owner events';
            END IF;
        END $do$
    """)
    for signature in OWNER_FUNCTIONS:
        op.execute(f"DROP FUNCTION public.{signature}")
    op.execute("DROP FUNCTION finex_private.finish_owner_action(text, public.users, text)")
    op.execute("DROP FUNCTION finex_private.begin_owner_action(integer, text, text, text)")
    op.execute("DROP TABLE finex_private.system_owner_events")
    op.execute("DROP FUNCTION finex_private.protect_owner_event()")
    op.execute(PREVIOUS_GUARD_ACCOUNT)
    op.execute(PREVIOUS_REQUIRE_VERIFIED_ACTOR)
