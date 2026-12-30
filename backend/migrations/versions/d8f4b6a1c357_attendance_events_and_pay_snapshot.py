"""Attendance events, session states and the pay frozen at approval

attendance_records is extended, not replaced. Its branch_id stays the branch the
employee is registered in at check-in and actual_hours stays the recorded hours.
Existing rows keep every value; they only get a status that follows from
checked_out_at. Rows approved before this revision keep an empty pay snapshot.

A trigger on attendance_records enforces, whatever the API does:
- a session starts open, in the employee's own branch;
- who, where and when it started never changes, nor does a recorded check-out;
- only another active manager of the session's branch approves the hours;
- approval freezes the wage in force at check-in, from user_wage_history. A later
  approval of other hours keeps that wage.

The 16 hour limit, the two minutes between scans and the exclusion of managers are
rules of the attendance service, which sets the needs_review status.

attendance_events holds the accepted scans and is append-only. The central QR code is
shared, so one qr_window is unique per employee only. QR codes are signed and not
stored; attendance_display_devices holds hashes of the credentials of branch screens,
because a user account for a screen would get cashboxes and a full session.

Revision ID: d8f4b6a1c357
Revises: c5e1f8a2d394
Create Date: 2026-12-22
"""
from typing import Sequence, Union

from alembic import op


revision: str = "d8f4b6a1c357"
down_revision: Union[str, Sequence[str], None] = "c5e1f8a2d394"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# What the API account may change in a session; the trigger fills the pay snapshot.
UPDATABLE = "checked_out_at, actual_hours, approved_hours, approved_by_user_id, approved_at"


def _for_api_account(statement: str) -> None:
    """The role does not exist in every database, e.g. a new development one."""
    op.execute(f"""
        DO $do$ BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finex_app') THEN
                {statement};
            END IF;
        END $do$
    """)


def upgrade() -> None:
    op.execute("""
        ALTER TABLE public.attendance_records
            ADD COLUMN status varchar(20) NOT NULL DEFAULT 'open',
            ADD COLUMN approval_status varchar(20) GENERATED ALWAYS AS
                (CASE WHEN approved_hours IS NULL THEN 'pending' ELSE 'approved' END) STORED,
            ADD COLUMN hourly_rate numeric(12, 2),
            ADD COLUMN pay_amount numeric(18, 2),
            ADD COLUMN currency_code varchar(3)
    """)
    op.execute("""
        UPDATE public.attendance_records SET status = 'closed'
        WHERE checked_out_at IS NOT NULL
    """)
    op.execute("""
        ALTER TABLE public.attendance_records
            ADD CONSTRAINT ck_attendance_status
                CHECK (status IN ('open', 'closed', 'needs_review')),
            ADD CONSTRAINT ck_attendance_closed_has_checkout
                CHECK ((status = 'closed') = (checked_out_at IS NOT NULL)),
            ADD CONSTRAINT ck_attendance_approved_is_closed
                CHECK (approved_hours IS NULL OR status = 'closed'),
            ADD CONSTRAINT ck_attendance_pay_snapshot
                CHECK (num_nonnulls(hourly_rate, pay_amount, currency_code) = 0
                       OR (num_nonnulls(approved_hours, hourly_rate, pay_amount,
                                        currency_code) = 4
                           AND hourly_rate >= 0
                           AND pay_amount = round(approved_hours * hourly_rate, 2))),
            ADD CONSTRAINT ck_attendance_currency_ils CHECK (currency_code = 'ILS'),
            ADD CONSTRAINT fk_attendance_currency
                FOREIGN KEY (currency_code) REFERENCES public.currencies (currency_code),
            ADD CONSTRAINT uq_attendance_id_user_branch
                UNIQUE (attendance_id, user_id, branch_id)
    """)
    # A forgotten session waits for the manager without blocking the next check-in.
    op.execute("DROP INDEX public.uq_attendance_open_user")
    op.execute("""
        CREATE UNIQUE INDEX uq_attendance_open_user
            ON public.attendance_records (user_id) WHERE status = 'open'
    """)

    op.execute("""
        CREATE FUNCTION public.guard_attendance_record() RETURNS trigger
            LANGUAGE plpgsql
            SET search_path TO 'pg_catalog', 'public', 'pg_temp'
        AS $function$
        BEGIN
            IF TG_OP = 'INSERT' THEN
                PERFORM 1 FROM public.users
                WHERE user_id = NEW.user_id AND branch_id = NEW.branch_id AND is_active
                FOR SHARE;
                IF NOT FOUND THEN
                    RAISE EXCEPTION 'Attendance belongs in the branch of an active employee'
                        USING ERRCODE = '42501';
                END IF;
                IF NEW.status <> 'open' OR num_nonnulls(
                    NEW.checked_out_at, NEW.actual_hours, NEW.approved_hours,
                    NEW.approved_by_user_id, NEW.approved_at, NEW.hourly_rate,
                    NEW.pay_amount, NEW.currency_code) > 0 THEN
                    RAISE EXCEPTION 'An attendance session starts open and unapproved'
                        USING ERRCODE = 'FX409';
                END IF;
                RETURN NEW;
            END IF;

            IF (NEW.attendance_id, NEW.user_id, NEW.branch_id, NEW.checked_in_at)
               IS DISTINCT FROM
               (OLD.attendance_id, OLD.user_id, OLD.branch_id, OLD.checked_in_at) THEN
                RAISE EXCEPTION 'The employee, branch and check-in time cannot be changed'
                    USING ERRCODE = 'FX409';
            END IF;

            IF OLD.status = 'closed' THEN
                IF (NEW.status, NEW.checked_out_at, NEW.actual_hours)
                   IS DISTINCT FROM (OLD.status, OLD.checked_out_at, OLD.actual_hours) THEN
                    RAISE EXCEPTION 'A closed attendance session cannot be changed'
                        USING ERRCODE = 'FX409';
                END IF;
            ELSIF NEW.checked_out_at IS NOT NULL THEN
                NEW.status := 'closed';
            ELSIF OLD.status = 'needs_review' AND NEW.status = 'open' THEN
                RAISE EXCEPTION 'A session under review cannot be reopened'
                    USING ERRCODE = 'FX409';
            END IF;

            IF (NEW.approved_hours, NEW.approved_by_user_id, NEW.approved_at)
               IS DISTINCT FROM
               (OLD.approved_hours, OLD.approved_by_user_id, OLD.approved_at) THEN
                IF NEW.approved_hours IS NULL OR NEW.approved_at IS NULL
                   OR NEW.status <> 'closed' THEN
                    RAISE EXCEPTION 'Only the hours of a closed session can be approved'
                        USING ERRCODE = 'FX409';
                END IF;
                PERFORM 1 FROM public.users
                WHERE user_id = NEW.approved_by_user_id AND user_id <> NEW.user_id
                  AND branch_id = NEW.branch_id AND role = 'manager' AND is_active;
                IF NOT FOUND THEN
                    RAISE EXCEPTION 'Only another manager of the branch can approve hours'
                        USING ERRCODE = '42501';
                END IF;
                NEW.hourly_rate := coalesce(OLD.hourly_rate, (
                    SELECT new_wage_ils FROM public.user_wage_history
                    WHERE user_id = NEW.user_id AND effective_at <= NEW.checked_in_at
                    ORDER BY effective_at DESC LIMIT 1));
                IF NEW.hourly_rate IS NULL THEN
                    RAISE EXCEPTION 'The employee had no hourly wage at check-in'
                        USING ERRCODE = 'FX409';
                END IF;
                NEW.pay_amount := round(NEW.approved_hours * NEW.hourly_rate, 2);
                NEW.currency_code := 'ILS';
            ELSIF (NEW.hourly_rate, NEW.pay_amount, NEW.currency_code)
                  IS DISTINCT FROM (OLD.hourly_rate, OLD.pay_amount, OLD.currency_code) THEN
                RAISE EXCEPTION 'Pay is set only by approving hours'
                    USING ERRCODE = 'FX409';
            END IF;
            RETURN NEW;
        END;
        $function$
    """)
    op.execute("REVOKE ALL ON FUNCTION public.guard_attendance_record() FROM PUBLIC")
    op.execute("""
        CREATE TRIGGER trg_guard_attendance_record
            BEFORE INSERT OR UPDATE ON public.attendance_records
            FOR EACH ROW EXECUTE FUNCTION public.guard_attendance_record()
    """)

    # A wage is in force until the next one starts, so periods never overlap; two
    # wages starting at the same moment would make the wage ambiguous.
    op.execute("""
        ALTER TABLE public.user_wage_history
            ADD CONSTRAINT uq_user_wage_history_effective UNIQUE (user_id, effective_at)
    """)

    op.execute("""
        CREATE TABLE public.attendance_events (
            event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            attendance_record_id integer NOT NULL,
            user_id integer NOT NULL,
            branch_id integer NOT NULL,
            event_type varchar(20) NOT NULL,
            occurred_at timestamptz NOT NULL,
            qr_window bigint NOT NULL,
            client_request_id uuid NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT ck_attendance_event_type
                CHECK (event_type IN ('check_in', 'check_out')),
            CONSTRAINT ck_attendance_event_qr_window CHECK (qr_window > 0),
            CONSTRAINT fk_attendance_event_record
                FOREIGN KEY (attendance_record_id, user_id, branch_id)
                REFERENCES public.attendance_records (attendance_id, user_id, branch_id)
                ON DELETE RESTRICT,
            CONSTRAINT uq_attendance_event_client_request UNIQUE (client_request_id),
            CONSTRAINT uq_attendance_event_user_window UNIQUE (user_id, qr_window),
            CONSTRAINT uq_attendance_event_record_type
                UNIQUE (attendance_record_id, event_type)
        )
    """)
    op.execute("""
        COMMENT ON COLUMN public.attendance_events.qr_window IS
            'Number of the 30 second QR period: floor(epoch seconds / 30)'
    """)
    op.execute("""
        CREATE FUNCTION public.protect_attendance_event() RETURNS trigger
            LANGUAGE plpgsql
            SET search_path TO 'pg_catalog', 'public', 'pg_temp'
        AS $function$
        BEGIN
            RAISE EXCEPTION 'Attendance events cannot be changed or deleted'
                USING ERRCODE = 'FX409';
        END;
        $function$
    """)
    op.execute("REVOKE ALL ON FUNCTION public.protect_attendance_event() FROM PUBLIC")
    op.execute("""
        CREATE TRIGGER trg_protect_attendance_event
            BEFORE UPDATE OR DELETE OR TRUNCATE ON public.attendance_events
            FOR EACH STATEMENT EXECUTE FUNCTION public.protect_attendance_event()
    """)

    op.execute("""
        CREATE TABLE public.attendance_display_devices (
            device_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            branch_id integer NOT NULL
                REFERENCES public.branches (branch_id) ON DELETE RESTRICT,
            device_name varchar(100) NOT NULL,
            token_hash varchar(64) NOT NULL UNIQUE,
            created_by_user_id integer NOT NULL
                REFERENCES public.users (user_id) ON DELETE RESTRICT,
            created_at timestamptz NOT NULL DEFAULT now(),
            revoked_at timestamptz,
            CONSTRAINT ck_attendance_device_token_hash CHECK (token_hash ~ '^[0-9a-f]{64}$')
        )
    """)
    op.execute("""
        CREATE INDEX ix_attendance_display_devices_branch_id
            ON public.attendance_display_devices (branch_id)
    """)

    _for_api_account("REVOKE UPDATE ON public.attendance_records FROM finex_app")
    _for_api_account(
        f"GRANT UPDATE ({UPDATABLE}, status) ON public.attendance_records TO finex_app"
    )
    _for_api_account("GRANT SELECT, INSERT ON public.attendance_events TO finex_app")
    _for_api_account(
        "GRANT SELECT, INSERT, UPDATE (revoked_at)"
        " ON public.attendance_display_devices TO finex_app"
    )


def downgrade() -> None:
    # The previous schema cannot hold these; removing them would lose attendance or pay.
    op.execute("""
        DO $do$ BEGIN
            IF EXISTS (SELECT 1 FROM public.attendance_events)
               OR EXISTS (SELECT 1 FROM public.attendance_display_devices)
               OR EXISTS (SELECT 1 FROM public.attendance_records
                          WHERE status = 'needs_review' OR hourly_rate IS NOT NULL) THEN
                RAISE EXCEPTION 'Attendance data of this revision exists; downgrade refused';
            END IF;
        END $do$
    """)
    op.execute("DROP TABLE public.attendance_display_devices")
    op.execute("DROP TABLE public.attendance_events")
    op.execute("DROP FUNCTION public.protect_attendance_event()")
    op.execute("""
        ALTER TABLE public.user_wage_history DROP CONSTRAINT uq_user_wage_history_effective
    """)
    op.execute("DROP TRIGGER trg_guard_attendance_record ON public.attendance_records")
    op.execute("DROP FUNCTION public.guard_attendance_record()")
    _for_api_account(f"REVOKE UPDATE ({UPDATABLE}) ON public.attendance_records FROM finex_app")
    _for_api_account("GRANT UPDATE ON public.attendance_records TO finex_app")
    op.execute("DROP INDEX public.uq_attendance_open_user")
    op.execute("""
        ALTER TABLE public.attendance_records
            DROP CONSTRAINT uq_attendance_id_user_branch,
            DROP CONSTRAINT fk_attendance_currency,
            DROP CONSTRAINT ck_attendance_currency_ils,
            DROP CONSTRAINT ck_attendance_pay_snapshot,
            DROP CONSTRAINT ck_attendance_approved_is_closed,
            DROP CONSTRAINT ck_attendance_closed_has_checkout,
            DROP CONSTRAINT ck_attendance_status,
            DROP COLUMN currency_code,
            DROP COLUMN pay_amount,
            DROP COLUMN hourly_rate,
            DROP COLUMN approval_status,
            DROP COLUMN status
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_attendance_open_user
            ON public.attendance_records (user_id) WHERE checked_out_at IS NULL
    """)
