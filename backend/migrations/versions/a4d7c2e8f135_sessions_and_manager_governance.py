"""Sessions belong to their user, and managers to their branch

Until now the API account could write any row of auth_sessions and auth_refresh_tokens. With
its database password alone one could plant a refresh token for a manager, and the API then
signed the attacker in as that manager. A manager could also remove the managers of another
branch, or as the only manager of a branch demote themselves.

New: guard_auth_session() with a trigger on auth_sessions and auth_refresh_tokens. It uses
finex_verified_actor() of f2b8d4c6e913 and binds every role except the owner of the table:
- only the verified user opens a session or gets a refresh token, and a token only in an own
  session that is still valid;
- the owner, the token, and the times of creation and expiry never change;
- what is revoked stays revoked;
- others may only revoke, and only if they just disabled the account or reset its password.

Changed: guard_user_account(). It locks the actor. Only a manager of a branch adds managers
to it, now also if it has none, and only another manager of the branch demotes, disables or
moves one. So no change through the API account leaves a branch without an active manager;
one manager is enough.

No table, column, constraint, grant or row changes, and no financial object.

Lock order as before: users in the order of their ids, sessions, then refresh tokens.

Downgrade restores guard_user_account() of f2b8d4c6e913 and drops the new objects.

Revision ID: a4d7c2e8f135
Revises: f2b8d4c6e913
Create Date: 2026-12-22
"""
from typing import Sequence, Union

from alembic import op


revision: str = "a4d7c2e8f135"
down_revision: Union[str, Sequence[str], None] = "f2b8d4c6e913"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


GUARD_SESSION = r"""
    CREATE FUNCTION public.guard_auth_session() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp
    AS $function$
    DECLARE
        -- The only columns that ever change.
        c_mutable CONSTANT text[] :=
            ARRAY['revoked_at', 'last_activity_at', 'replaced_by_token_id'];
        v_actor integer;
    BEGIN
        IF current_user = (SELECT pg_get_userbyid(relowner) FROM pg_class
                           WHERE oid = TG_RELID) THEN
            RETURN NEW;
        END IF;
        v_actor := public.finex_verified_actor();

        IF TG_OP = 'INSERT' THEN
            PERFORM 1 FROM public.users
            WHERE user_id = NEW.user_id AND user_id = v_actor AND is_active;
            IF NOT FOUND OR NEW.revoked_at IS NOT NULL THEN
                RAISE EXCEPTION 'Only the verified user can open a session'
                    USING ERRCODE = '42501';
            END IF;
            NEW.created_at := transaction_timestamp();
            IF TG_TABLE_NAME = 'auth_sessions' THEN
                NEW.last_activity_at := NEW.created_at;
                IF NEW.expires_at > NEW.created_at + interval '31 days' THEN
                    RAISE EXCEPTION 'The session is too long' USING ERRCODE = '42501';
                END IF;
            ELSE
                PERFORM 1 FROM public.auth_sessions
                WHERE session_id = NEW.session_id AND user_id = NEW.user_id
                  AND revoked_at IS NULL AND expires_at > clock_timestamp()
                  AND expires_at >= NEW.expires_at;
                IF NOT FOUND OR NEW.replaced_by_token_id IS NOT NULL THEN
                    RAISE EXCEPTION 'A refresh token needs a valid session of its user'
                        USING ERRCODE = '42501';
                END IF;
            END IF;
            RETURN NEW;
        END IF;

        IF to_jsonb(NEW) - c_mutable <> to_jsonb(OLD) - c_mutable
           OR (OLD.revoked_at IS NOT NULL
               AND NEW.revoked_at IS DISTINCT FROM OLD.revoked_at) THEN
            RAISE EXCEPTION 'Sessions and tokens can only be revoked' USING ERRCODE = '42501';
        END IF;
        IF v_actor = OLD.user_id THEN
            IF TG_TABLE_NAME = 'auth_refresh_tokens' THEN
                IF NEW.replaced_by_token_id IS DISTINCT FROM OLD.replaced_by_token_id
                   AND (OLD.replaced_by_token_id IS NOT NULL OR NOT EXISTS (
                       SELECT 1 FROM public.auth_refresh_tokens
                       WHERE token_id = NEW.replaced_by_token_id
                         AND token_id <> OLD.token_id AND session_id = OLD.session_id)) THEN
                    RAISE EXCEPTION 'A token is replaced once, in its own session'
                        USING ERRCODE = '42501';
                END IF;
            END IF;
            RETURN NEW;
        END IF;

        -- Someone else: after disabling the account or resetting its password.
        PERFORM 1
        FROM public.users a, public.users u
        WHERE a.user_id = v_actor AND a.is_active AND NOT a.must_change_password
          AND u.user_id = OLD.user_id
          AND CASE WHEN a.role = 'manager' AND a.branch_id = u.branch_id
                   THEN u.must_change_password OR NOT u.is_active
                   ELSE NOT u.is_active AND u.role <> 'manager'
                        AND (a.role = 'manager' OR a.can_manage_users) END;
        IF NOT FOUND OR to_jsonb(NEW) - 'revoked_at' <> to_jsonb(OLD) - 'revoked_at' THEN
            RAISE EXCEPTION 'The session belongs to someone else' USING ERRCODE = '42501';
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

# Exactly the function that f2b8d4c6e913 created.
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
        SELECT * INTO v_actor FROM public.users
        WHERE user_id = public.finex_verified_actor() AND is_active;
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

        -- Nobody becomes a manager of a branch without a manager of that branch, except
        -- the first one.
        IF NEW.role = 'manager' AND (NEW.role, NEW.branch_id, NEW.is_active) IS DISTINCT FROM
               (v_old ->> 'role', (v_old ->> 'branch_id')::integer,
                (v_old ->> 'is_active')::boolean)
           AND (NEW.is_active OR v_old ->> 'role' IS DISTINCT FROM 'manager')
           AND NOT (v_manager AND (v_actor.branch_id = NEW.branch_id OR NOT EXISTS (
               SELECT 1 FROM public.users
               WHERE branch_id = NEW.branch_id AND role = 'manager' AND is_active
                 AND user_id <> NEW.user_id))) THEN
            RAISE EXCEPTION 'Only a manager of the branch can add a manager to it'
                USING ERRCODE = '42501';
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

TABLES = ("auth_sessions", "auth_refresh_tokens")


def upgrade() -> None:
    op.execute(GUARD_ACCOUNT)
    op.execute(GUARD_SESSION)
    op.execute("REVOKE ALL ON FUNCTION public.guard_auth_session() FROM PUBLIC")
    for table in TABLES:
        op.execute(f"CREATE TRIGGER trg_guard_auth_session BEFORE INSERT OR UPDATE"
                   f" ON public.{table}"
                   f" FOR EACH ROW EXECUTE FUNCTION public.guard_auth_session()")


def downgrade() -> None:
    for table in TABLES:
        op.execute(f"DROP TRIGGER trg_guard_auth_session ON public.{table}")
    op.execute("DROP FUNCTION public.guard_auth_session()")
    op.execute(PREVIOUS_GUARD_ACCOUNT)
