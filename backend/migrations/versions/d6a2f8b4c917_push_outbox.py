"""Devices and an outbox for push messages about notifications

A push message only says that something is new. The notification of b7e2d9f4c581 stays the
record of the event; nothing here can change or lose one.

push_devices holds the Firebase installation (FID) of each session. A session has one
device and a device one session: who signs in on a phone takes it over. The user is that of
the session, so whatever revokes a session (sign-out, a new password, a disabled account)
also deletes its device, by a trigger.

push_outbox gets one row per device in the transaction that stores a notification. If that
fails, the notification is stored all the same. event_id is random and all that a message
carries. app/push_worker.py claims rows, sends them and reports. Each claim checks again
whether the user may still see the notification; if not, or if it was read, the row is
dropped. Rows are kept 30 days.

The API account cannot touch the tables. It calls
- finex_api_register_push_device(), finex_api_unregister_push_device(): the verified actor,
  for a session of their own;
- finex_api_push_event(): the notification of an event_id, for its user only;
- finex_push_claim(), finex_push_finish(), finex_push_clean(): with the proof of the API
  itself, user 0, never that of a person.

Downgrade drops both tables. Notifications are not touched.

Revision ID: d6a2f8b4c917
Revises: f7d3a9c1e584
Create Date: 2026-12-24
"""
from typing import Sequence, Union

from alembic import op


revision: str = "d6a2f8b4c917"
down_revision: Union[str, Sequence[str], None] = "f7d3a9c1e584"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


TABLES = """
    CREATE TABLE public.push_devices (
        device_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        session_id integer NOT NULL UNIQUE
            REFERENCES public.auth_sessions (session_id) ON DELETE CASCADE,
        fid varchar(200) NOT NULL UNIQUE CHECK (fid ~ '^[A-Za-z0-9_-]{20,200}$'),
        platform varchar(10) NOT NULL CHECK (platform = 'android'),
        registered_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        last_seen_at timestamptz NOT NULL DEFAULT clock_timestamp()
    );
    -- device_id has no foreign key: storing a notification must not wait for a sign-out.
    CREATE TABLE public.push_outbox (
        outbox_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        notification_id integer NOT NULL
            REFERENCES public.notifications (notification_id) ON DELETE CASCADE,
        device_id bigint NOT NULL,
        event_id uuid NOT NULL UNIQUE DEFAULT gen_random_uuid(),
        status varchar(10) NOT NULL DEFAULT 'pending'
            CHECK (status IN ('pending', 'sent', 'failed', 'dropped')),
        attempts integer NOT NULL DEFAULT 0,
        next_attempt_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        last_error varchar(100),
        created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        finished_at timestamptz,
        UNIQUE (notification_id, device_id),
        CHECK ((status = 'pending') = (finished_at IS NULL))
    );
    CREATE INDEX ix_push_outbox_due ON public.push_outbox (next_attempt_at)
        WHERE status = 'pending';
    REVOKE ALL ON public.push_devices, public.push_outbox FROM PUBLIC;
"""

ENQUEUE = """
    CREATE FUNCTION finex_private.enqueue_push() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    BEGIN
        INSERT INTO public.push_outbox (notification_id, device_id)
        SELECT NEW.notification_id, d.device_id
        FROM public.push_devices d JOIN public.auth_sessions s USING (session_id)
        WHERE s.user_id = NEW.user_id AND s.revoked_at IS NULL
          AND s.expires_at > clock_timestamp();
        RETURN NULL;
    EXCEPTION WHEN OTHERS THEN
        -- The notification matters, its push does not.
        RAISE WARNING 'push of notification % was not queued: %', NEW.notification_id, SQLSTATE;
        RETURN NULL;
    END;
    $function$
"""

FORGET = """
    CREATE FUNCTION finex_private.forget_push_device() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    BEGIN
        DELETE FROM public.push_devices WHERE session_id = NEW.session_id;
        RETURN NULL;
    END;
    $function$
"""

LOCK_SESSION = """
    CREATE FUNCTION finex_private.lock_own_session(p_session_id integer) RETURNS void
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp
    AS $function$
    BEGIN
        -- Like a sign-out: the session first, its device second.
        PERFORM 1 FROM public.auth_sessions s JOIN public.users u USING (user_id)
        WHERE s.session_id = p_session_id AND s.user_id = public.finex_verified_actor()
          AND s.revoked_at IS NULL AND s.expires_at > clock_timestamp()
          AND u.is_active AND NOT u.must_change_password
        FOR NO KEY UPDATE OF s;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Not an active session of the verified actor'
                USING ERRCODE = '42501';
        END IF;
    END;
    $function$
"""

REGISTER = """
    CREATE FUNCTION public.finex_api_register_push_device(
        p_session_id integer, p_fid text, p_platform text
    ) RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    BEGIN
        PERFORM finex_private.lock_own_session(p_session_id);
        -- Firebase may give the same phone a new FID.
        DELETE FROM public.push_devices WHERE session_id = p_session_id AND fid <> p_fid;
        -- A phone that another session used becomes a new device: what waits for the old
        -- one is never sent to the new user.
        DELETE FROM public.push_devices WHERE fid = p_fid AND session_id <> p_session_id;
        INSERT INTO public.push_devices (session_id, fid, platform)
        VALUES (p_session_id, p_fid, p_platform)
        ON CONFLICT (session_id) DO UPDATE SET last_seen_at = clock_timestamp();
    END;
    $function$
"""

UNREGISTER = """
    CREATE FUNCTION public.finex_api_unregister_push_device(p_session_id integer)
    RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    BEGIN
        PERFORM finex_private.lock_own_session(p_session_id);
        DELETE FROM public.push_devices WHERE session_id = p_session_id;
    END;
    $function$
"""

EVENT = """
    CREATE FUNCTION public.finex_api_push_event(p_event_id uuid) RETURNS integer
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
        SELECT n.notification_id
        FROM public.push_outbox o JOIN public.notifications n USING (notification_id)
        WHERE o.event_id = p_event_id AND n.user_id = public.finex_verified_actor()
    $function$
"""

# The FID to send to, or null if nothing may be sent any more.
TARGET = """
    CREATE FUNCTION finex_private.push_target(o public.push_outbox) RETURNS text
    LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp
    AS $function$
        SELECT d.fid
        FROM public.push_devices d
        JOIN public.auth_sessions s USING (session_id)
        JOIN public.users u ON u.user_id = s.user_id
        JOIN public.notifications n
            ON n.notification_id = o.notification_id AND n.user_id = u.user_id
        WHERE d.device_id = o.device_id
          AND s.revoked_at IS NULL AND s.expires_at > clock_timestamp()
          AND u.is_active AND NOT u.must_change_password
          AND NOT n.is_read AND n.branch_id = u.branch_id
          AND (NOT n.for_managers OR u.role = 'manager')
          AND o.created_at > clock_timestamp() - interval '24 hours'
    $function$
"""

REQUIRE_API = """
    CREATE FUNCTION finex_private.require_api_itself() RETURNS void
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp
    AS $function$
    BEGIN
        IF public.finex_verified_actor() IS DISTINCT FROM 0 THEN
            RAISE EXCEPTION 'Only the API itself sends push messages' USING ERRCODE = '42501';
        END IF;
    END;
    $function$
"""

# A claim lasts two minutes. A worker that dies leaves its rows to the next claim.
CLAIM = """
    CREATE FUNCTION public.finex_push_claim(p_limit integer)
    RETURNS TABLE (outbox_id bigint, fid text, event_id uuid, attempts integer)
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    #variable_conflict use_column
    BEGIN
        PERFORM finex_private.require_api_itself();
        RETURN QUERY
        WITH due AS MATERIALIZED (
            SELECT o.outbox_id AS id, finex_private.push_target(o) AS target
            FROM public.push_outbox o
            WHERE o.status = 'pending' AND o.next_attempt_at <= clock_timestamp()
            ORDER BY o.next_attempt_at, o.outbox_id LIMIT p_limit
            FOR UPDATE SKIP LOCKED
        ), taken AS (
            UPDATE public.push_outbox o SET
                status = CASE WHEN due.target IS NULL THEN 'dropped' ELSE 'pending' END,
                finished_at = CASE WHEN due.target IS NULL THEN clock_timestamp() END,
                attempts = o.attempts + (due.target IS NOT NULL)::integer,
                next_attempt_at = clock_timestamp() + interval '2 minutes'
            FROM due WHERE o.outbox_id = due.id
            RETURNING o.outbox_id, due.target, o.event_id, o.attempts
        )
        SELECT t.outbox_id, t.target, t.event_id, t.attempts FROM taken t
        WHERE t.target IS NOT NULL;
    END;
    $function$
"""

FINISH = """
    CREATE FUNCTION public.finex_push_finish(
        p_outbox_id bigint, p_outcome text, p_error text, p_wait_seconds integer, p_fid text
    ) RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    BEGIN
        PERFORM finex_private.require_api_itself();
        IF p_outcome NOT IN ('sent', 'failed', 'retry', 'unregistered') THEN
            RAISE EXCEPTION 'Unknown outcome';
        END IF;
        UPDATE public.push_outbox SET
            status = CASE WHEN p_outcome = 'sent' THEN 'sent'
                          WHEN p_outcome = 'retry' AND attempts < 8 THEN 'pending'
                          ELSE 'failed' END,
            finished_at = CASE WHEN p_outcome = 'retry' AND attempts < 8 THEN NULL
                               ELSE clock_timestamp() END,
            next_attempt_at = clock_timestamp()
                + make_interval(secs => greatest(coalesce(p_wait_seconds, 0), 0)),
            last_error = left(p_error, 100)
        WHERE outbox_id = p_outbox_id AND status = 'pending';
        IF p_outcome = 'unregistered' THEN
            DELETE FROM public.push_devices WHERE fid = p_fid;
        END IF;
    END;
    $function$
"""

CLEAN = """
    CREATE FUNCTION public.finex_push_clean() RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    BEGIN
        PERFORM finex_private.require_api_itself();
        -- Sessions end after 30 days at most, so no older device stays either.
        DELETE FROM public.push_devices d USING public.auth_sessions s
        WHERE s.session_id = d.session_id
          AND (s.revoked_at IS NOT NULL OR s.expires_at <= clock_timestamp());
        DELETE FROM public.push_outbox
        WHERE finished_at < clock_timestamp() - interval '30 days';
    END;
    $function$
"""

API_FUNCTIONS = (
    "finex_api_register_push_device(integer, text, text)",
    "finex_api_unregister_push_device(integer)",
    "finex_api_push_event(uuid)",
    "finex_push_claim(integer)",
    "finex_push_finish(bigint, text, text, integer, text)",
    "finex_push_clean()",
)


def _for_api_account(statement: str) -> None:
    op.execute(f"""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finex_app') THEN
                {statement};
            END IF;
        END $$
    """)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    op.execute(TABLES)
    _for_api_account("REVOKE ALL ON public.push_devices, public.push_outbox FROM finex_app")
    for function in (ENQUEUE, FORGET, LOCK_SESSION, REGISTER, UNREGISTER, EVENT, TARGET,
                     REQUIRE_API, CLAIM, FINISH, CLEAN):
        op.execute(function)
    op.execute("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA finex_private FROM PUBLIC")
    for signature in API_FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION public.{signature} FROM PUBLIC")
        _for_api_account(f"GRANT EXECUTE ON FUNCTION public.{signature} TO finex_app")
    op.execute("CREATE TRIGGER trg_enqueue_push AFTER INSERT ON public.notifications"
               " FOR EACH ROW EXECUTE FUNCTION finex_private.enqueue_push()")
    op.execute("CREATE TRIGGER trg_forget_push_device AFTER UPDATE OF revoked_at"
               " ON public.auth_sessions FOR EACH ROW"
               " WHEN (OLD.revoked_at IS NULL AND NEW.revoked_at IS NOT NULL)"
               " EXECUTE FUNCTION finex_private.forget_push_device()")


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    op.execute("DROP TRIGGER trg_enqueue_push ON public.notifications")
    op.execute("DROP TRIGGER trg_forget_push_device ON public.auth_sessions")
    for signature in API_FUNCTIONS:
        op.execute(f"DROP FUNCTION public.{signature}")
    for signature in ("enqueue_push()", "forget_push_device()", "lock_own_session(integer)",
                      "push_target(public.push_outbox)", "require_api_itself()"):
        op.execute(f"DROP FUNCTION finex_private.{signature}")
    op.execute("DROP TABLE public.push_outbox, public.push_devices")
