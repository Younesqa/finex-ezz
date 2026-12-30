"""A demoted manager loses the manager permissions and all sessions

Two triggers on public.users act when the role changes from manager to something else, in
the same transaction and whoever changes it, also the owner of the table:
- trg_clear_manager_permissions switches off every permission that a new employee does not
  have. Issuing and paying out transfers stay as they are stored;
- trg_end_manager_sessions revokes all sessions and refresh tokens. Access tokens are bound
  to a session, so they end too.
Who may demote whom is still decided by guard_user_account(), which is not changed.

No row that exists is changed: someone demoted before this revision keeps the permissions.

Lock order: the user, then sessions, then refresh tokens.

Revision ID: c6f2a8d4e137
Revises: b3d7e1f5a926
Create Date: 2026-12-22
"""
from typing import Sequence, Union

from alembic import op


revision: str = "c6f2a8d4e137"
down_revision: Union[str, Sequence[str], None] = "b3d7e1f5a926"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


CLEAR_PERMISSIONS = """
    CREATE FUNCTION public.clear_manager_permissions() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp
    AS $function$
    BEGIN
        NEW.can_manage_exchange_rates := false;
        NEW.can_manage_branches := false;
        NEW.can_manage_users := false;
        NEW.can_manage_system_settings := false;
        NEW.can_trade_currency := false;
        NEW.can_view_financial_reports := false;
        NEW.can_manage_cashboxes := false;
        NEW.can_view_customer_documents := false;
        NEW.can_view_customers := false;
        NEW.can_manage_customers := false;
        RETURN NEW;
    END;
    $function$
"""

# SECURITY DEFINER: guard_auth_session() lets nobody else end sessions of an active user.
END_SESSIONS = """
    CREATE FUNCTION public.end_manager_sessions() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    BEGIN
        PERFORM 1 FROM public.auth_sessions WHERE user_id = NEW.user_id
        ORDER BY session_id FOR UPDATE;
        UPDATE public.auth_sessions SET revoked_at = clock_timestamp()
        WHERE user_id = NEW.user_id AND revoked_at IS NULL;
        UPDATE public.auth_refresh_tokens SET revoked_at = clock_timestamp()
        WHERE user_id = NEW.user_id AND revoked_at IS NULL;
        RETURN NULL;
    END;
    $function$
"""

# BEFORE triggers run in the order of their names: this one before trg_guard_user_account.
TRIGGERS = (
    ("trg_clear_manager_permissions", "BEFORE", "clear_manager_permissions"),
    ("trg_end_manager_sessions", "AFTER", "end_manager_sessions"),
)


def upgrade() -> None:
    op.execute(CLEAR_PERMISSIONS)
    op.execute(END_SESSIONS)
    for name, moment, function in TRIGGERS:
        op.execute(f"REVOKE ALL ON FUNCTION public.{function}() FROM PUBLIC")
        op.execute(f"""
            CREATE TRIGGER {name} {moment} UPDATE OF role ON public.users
                FOR EACH ROW WHEN (OLD.role = 'manager' AND NEW.role <> 'manager')
                EXECUTE FUNCTION public.{function}()
        """)


def downgrade() -> None:
    for name, _, function in TRIGGERS:
        op.execute(f"DROP TRIGGER {name} ON public.users")
        op.execute(f"DROP FUNCTION public.{function}()")
