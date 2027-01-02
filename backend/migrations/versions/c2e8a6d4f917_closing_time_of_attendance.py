"""A manager sets when the working hours of the branch end

attendance_closing_times holds one time of the day (in Hebron) for each branch that has one.
A session that is still open then ends at that time; the API does that, as it does with
sessions of more than 16 hours. Without a closing time nothing changes: only a scan or a
manager ends a session.

finex_api_set_closing_time() is the only way to change it, for managers and their own branch.
NULL removes it. Every change is written to audit_logs.

Downgrade drops the times. Sessions that ended by them stay as they are.

Revision ID: c2e8a6d4f917
Revises: b9d5f7a3e821
Create Date: 2027-01-02
"""
from typing import Sequence, Union

from alembic import op


revision: str = "c2e8a6d4f917"
down_revision: Union[str, Sequence[str], None] = "b9d5f7a3e821"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


SIGNATURE = "public.finex_api_set_closing_time(time)"

SET = """
    CREATE FUNCTION public.finex_api_set_closing_time(p_closes_at time) RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    DECLARE
        v_actor public.users;
        v_old time;
    BEGIN
        PERFORM finex_private.require_actor(public.finex_verified_actor(), NULL);
        -- The role and the branch stay the same until the end.
        SELECT * INTO STRICT v_actor FROM public.users
        WHERE user_id = public.finex_verified_actor() FOR SHARE;
        IF v_actor.role <> 'manager' THEN
            RAISE EXCEPTION 'Only a manager sets the closing time' USING ERRCODE = '42501';
        END IF;
        PERFORM pg_advisory_xact_lock(hashtext('finex_closing_time'), v_actor.branch_id);
        SELECT closes_at INTO v_old FROM public.attendance_closing_times
        WHERE branch_id = v_actor.branch_id;
        IF v_old IS NOT DISTINCT FROM p_closes_at THEN
            RETURN;
        END IF;
        IF p_closes_at IS NULL THEN
            DELETE FROM public.attendance_closing_times WHERE branch_id = v_actor.branch_id;
        ELSE
            INSERT INTO public.attendance_closing_times (branch_id, closes_at, updated_by)
            VALUES (v_actor.branch_id, p_closes_at, v_actor.user_id)
            ON CONFLICT (branch_id) DO UPDATE
            SET closes_at = excluded.closes_at, updated_by = excluded.updated_by,
                updated_at = clock_timestamp();
        END IF;
        INSERT INTO public.audit_logs
            (user_id, action, entity_type, entity_id, old_values, new_values, details)
        VALUES (v_actor.user_id, 'SET_ATTENDANCE_CLOSING_TIME', 'branch', v_actor.branch_id,
                jsonb_build_object('closes_at', v_old),
                jsonb_build_object('closes_at', p_closes_at), 'Closing time changed');
    END;
    $function$
"""


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    op.execute("""
        CREATE TABLE public.attendance_closing_times (
            branch_id integer PRIMARY KEY REFERENCES public.branches (branch_id),
            closes_at time NOT NULL
                CONSTRAINT ck_closing_time_minutes CHECK (extract(second FROM closes_at) = 0),
            updated_by integer NOT NULL REFERENCES public.users (user_id),
            updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
        )
    """)
    op.execute(SET)
    op.execute("REVOKE ALL ON public.attendance_closing_times FROM PUBLIC, finex_app")
    op.execute("GRANT SELECT ON public.attendance_closing_times TO finex_app")
    op.execute(f"REVOKE ALL ON FUNCTION {SIGNATURE} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {SIGNATURE} TO finex_app")


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    op.execute(f"DROP FUNCTION {SIGNATURE}")
    op.execute("DROP TABLE public.attendance_closing_times")
