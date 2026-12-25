"""Audited correction of attendance times before approval

Replaces the function guard_attendance_record() and grants one column. No table, column,
constraint, index or row changes.

Until its hours are approved, a manager may correct the check-in and check-out of a
closed session or of one under review, which this closes. The database requires, whatever
the API does:
- times in order, not in the future and not overlapping another session of the employee,
  where a session without a check-out counts as still going on;
- recorded hours that equal the corrected times;
- the audit event attendance_time_corrected in the same transaction, with the exact old
  and new times, a reason, and as actor another active manager of the session's branch.
  The API account can only read and add audit events;
- approved hours within the recorded hours. So far only the API checked this.
The employee, the branch, the scans in attendance_events and the wage frozen by an
approval stay unchangeable. An open session is still closed only by a scan.

The database cannot know which person uses the API account: it trusts the API to name the
signed-in manager as the actor.

Lock order everywhere: the employee in users, then the attendance record.

Downgrade restores the function of d8f4b6a1c357 and revokes the column. Corrected
sessions and their audit events stay.

Revision ID: e7a9c2d5f468
Revises: d8f4b6a1c357
Create Date: 2026-12-22
"""
from typing import Sequence, Union

from alembic import op


revision: str = "e7a9c2d5f468"
down_revision: Union[str, Sequence[str], None] = "d8f4b6a1c357"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


GUARD = """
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

            IF (NEW.attendance_id, NEW.user_id, NEW.branch_id)
               IS DISTINCT FROM (OLD.attendance_id, OLD.user_id, OLD.branch_id) THEN
                RAISE EXCEPTION 'The employee and branch of a session cannot be changed'
                    USING ERRCODE = 'FX409';
            END IF;

            IF OLD.status = 'open' THEN
                -- The scan of the employee, or a session left open for too long.
                IF NEW.checked_in_at <> OLD.checked_in_at THEN
                    RAISE EXCEPTION 'The times of an open session cannot be corrected'
                        USING ERRCODE = 'FX409';
                END IF;
                IF NEW.checked_out_at IS NOT NULL THEN
                    NEW.status := 'closed';
                END IF;
            ELSIF (NEW.status, NEW.checked_in_at, NEW.checked_out_at, NEW.actual_hours)
                  IS DISTINCT FROM
                  (OLD.status, OLD.checked_in_at, OLD.checked_out_at, OLD.actual_hours) THEN
                -- A correction by a manager. It always ends with a closed session.
                IF num_nonnulls(OLD.approved_hours, NEW.approved_hours) > 0 THEN
                    RAISE EXCEPTION 'The times of an approved session cannot be changed'
                        USING ERRCODE = 'FX409';
                END IF;
                IF NEW.checked_out_at IS NULL OR NEW.status NOT IN (OLD.status, 'closed') THEN
                    RAISE EXCEPTION 'A corrected session must be closed, it cannot be reopened'
                        USING ERRCODE = 'FX409';
                END IF;
                NEW.status := 'closed';
                IF NEW.checked_in_at >= NEW.checked_out_at THEN
                    RAISE EXCEPTION 'The check-out must come after the check-in'
                        USING ERRCODE = 'FX409';
                END IF;
                IF greatest(NEW.checked_in_at, NEW.checked_out_at) > clock_timestamp() THEN
                    RAISE EXCEPTION 'Corrected times cannot be in the future'
                        USING ERRCODE = 'FX409';
                END IF;
                IF NEW.actual_hours IS DISTINCT FROM round(
                    extract(epoch FROM NEW.checked_out_at - NEW.checked_in_at) / 3600, 2) THEN
                    RAISE EXCEPTION 'The recorded hours must equal the corrected times'
                        USING ERRCODE = 'FX409';
                END IF;

                -- One scan or correction per employee at a time. The next query then sees
                -- what the previous one committed. No check-out means still going on.
                PERFORM 1 FROM public.users WHERE user_id = NEW.user_id FOR NO KEY UPDATE;
                PERFORM 1 FROM public.attendance_records r
                WHERE r.user_id = NEW.user_id AND r.attendance_id <> NEW.attendance_id
                  AND r.checked_in_at < NEW.checked_out_at
                  AND coalesce(r.checked_out_at, 'infinity') > NEW.checked_in_at;
                IF FOUND THEN
                    RAISE EXCEPTION 'Corrected times overlap another session'
                        USING ERRCODE = 'FX409';
                END IF;

                -- The audit event of this transaction, which must describe this change.
                PERFORM 1
                FROM public.user_audit_events e
                JOIN public.users m ON m.user_id = e.actor_user_id
                WHERE e.event_type = 'attendance_time_corrected'
                  AND e.created_at = transaction_timestamp()
                  AND e.target_user_id = NEW.user_id
                  AND e.branch_id = NEW.branch_id
                  AND e.changes ->> 'attendance_id' = NEW.attendance_id::text
                  AND length(regexp_replace(e.changes ->> 'reason', '\\s', '', 'g')) >= 5
                  AND e.changes -> 'checked_in_at' ?& ARRAY['old', 'new']
                  AND e.changes -> 'checked_out_at' ?& ARRAY['old', 'new']
                  AND (e.changes #>> '{checked_in_at,old}')::timestamptz
                      = OLD.checked_in_at
                  AND (e.changes #>> '{checked_in_at,new}')::timestamptz
                      = NEW.checked_in_at
                  AND (e.changes #>> '{checked_out_at,old}')::timestamptz
                      IS NOT DISTINCT FROM OLD.checked_out_at
                  AND (e.changes #>> '{checked_out_at,new}')::timestamptz
                      = NEW.checked_out_at
                  AND m.user_id <> NEW.user_id AND m.branch_id = NEW.branch_id
                  AND m.role = 'manager' AND m.is_active;
                IF NOT FOUND THEN
                    RAISE EXCEPTION 'A correction needs the audit event of a branch manager'
                        USING ERRCODE = '42501';
                END IF;
            END IF;

            IF (NEW.approved_hours, NEW.approved_by_user_id, NEW.approved_at)
               IS DISTINCT FROM
               (OLD.approved_hours, OLD.approved_by_user_id, OLD.approved_at) THEN
                IF NEW.approved_hours IS NULL OR NEW.approved_at IS NULL
                   OR NEW.status <> 'closed' THEN
                    RAISE EXCEPTION 'Only the hours of a closed session can be approved'
                        USING ERRCODE = 'FX409';
                END IF;
                IF (NEW.approved_hours <= NEW.actual_hours) IS NOT TRUE THEN
                    RAISE EXCEPTION 'Approved hours cannot exceed the recorded hours'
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
        """

# Exactly the body that d8f4b6a1c357 created.
PREVIOUS_GUARD = """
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
        """


def _replace_guard(body: str) -> None:
    op.execute(f"""
        CREATE OR REPLACE FUNCTION public.guard_attendance_record() RETURNS trigger
        LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp
        AS $function${body}$function$
    """)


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
    _replace_guard(GUARD)
    _for_api_account("GRANT UPDATE (checked_in_at) ON public.attendance_records TO finex_app")


def downgrade() -> None:
    _for_api_account("REVOKE UPDATE (checked_in_at) ON public.attendance_records FROM finex_app")
    _replace_guard(PREVIOUS_GUARD)
