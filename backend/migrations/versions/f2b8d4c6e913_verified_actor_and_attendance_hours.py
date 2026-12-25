"""Verified actors, and approved hours that need a wage, a reason and an audit event

Until now the database believed whatever user id the API account named. So SQL through that
account could approve hours as any manager, write audit events and backdated wages, or make
anyone a manager. The checks of e7a9c2d5f468 rest on the same trust.

Verified actor. The API signs "transaction id : user id" with a key derived from its
SECRET_KEY and puts the proof in the setting finex.actor of the transaction.
finex_verified_actor() returns the user only if the HMAC is right. The API account can
neither read the key nor use a proof in another transaction. The key is NOT installed here:
run "python -m app.install_actor_key" as the owner afterwards. Without it every protected
operation is refused.

New objects:
- schema finex_private with the table actor_key; no access for the API account;
- finex_verified_actor();
- finex_api_review_attendance_hours() and finex_api_correct_attendance(), the only ways for
  the API account to approve, modify or correct. They write the audit event themselves;
- triggers trg_require_verified_actor on user_audit_events, auth_audit_events and
  user_branch_history, trg_guard_user_wage_history, and trg_guard_user_account on users.
They bind every role except the owner of the table.

Changed: guard_attendance_record() also requires recorded hours that equal the times, a wage
above zero, and the matching audit event, with a reason when approved hours change.
Revoked from finex_app: UPDATE of approved_hours, approved_by_user_id, approved_at and
checked_in_at on attendance_records.

No table, column or row that exists is changed, and no financial object.

Lock order everywhere: users in the order of their ids, then the attendance record.

Downgrade restores the function of e7a9c2d5f468 and its grants, and drops the new objects.

Revision ID: f2b8d4c6e913
Revises: e7a9c2d5f468
Create Date: 2026-12-22
"""
from typing import Sequence, Union

from alembic import op


revision: str = "f2b8d4c6e913"
down_revision: Union[str, Sequence[str], None] = "e7a9c2d5f468"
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
                    IF NEW.actual_hours IS DISTINCT FROM round(
                        extract(epoch FROM NEW.checked_out_at - NEW.checked_in_at) / 3600,
                        2) THEN
                        RAISE EXCEPTION 'The recorded hours must equal the recorded times'
                            USING ERRCODE = 'FX409';
                    END IF;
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
                IF NEW.actual_hours IS DISTINCT FROM round(
                    extract(epoch FROM NEW.checked_out_at - NEW.checked_in_at) / 3600, 2) THEN
                    RAISE EXCEPTION 'The recorded hours are missing or do not match the times'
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
                -- The audit event of this transaction, which must describe this change.
                PERFORM 1 FROM public.user_audit_events e
                WHERE e.event_type = CASE WHEN OLD.approved_hours IS NULL
                          THEN 'attendance_hours_approved' ELSE 'attendance_hours_modified' END
                  AND e.created_at = transaction_timestamp()
                  AND e.actor_user_id = NEW.approved_by_user_id
                  AND e.target_user_id = NEW.user_id
                  AND e.branch_id = NEW.branch_id
                  AND e.changes ->> 'attendance_id' = NEW.attendance_id::text
                  AND e.changes #>> '{approved_hours,old}'
                      IS NOT DISTINCT FROM OLD.approved_hours::text
                  AND e.changes #>> '{approved_hours,new}' = NEW.approved_hours::text
                  AND (OLD.approved_hours IS NULL OR length(
                          regexp_replace(e.changes ->> 'reason', '\\s', '', 'g')) >= 5);
                IF NOT FOUND THEN
                    RAISE EXCEPTION 'Approved hours need their audit event, a change also a reason'
                        USING ERRCODE = '42501';
                END IF;
                -- The version of the approval: it differs after every change.
                NEW.approved_at := greatest(
                    clock_timestamp(), OLD.approved_at + interval '1 microsecond');
                NEW.hourly_rate := coalesce(OLD.hourly_rate, (
                    SELECT new_wage_ils FROM public.user_wage_history
                    WHERE user_id = NEW.user_id AND effective_at <= NEW.checked_in_at
                    ORDER BY effective_at DESC LIMIT 1));
                IF (NEW.hourly_rate > 0) IS NOT TRUE THEN
                    RAISE EXCEPTION 'The employee had no hourly wage above zero at check-in'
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

# Exactly the body that e7a9c2d5f468 created.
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


VERIFIED_ACTOR = """
    CREATE FUNCTION public.finex_verified_actor() RETURNS integer
    LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    DECLARE
        v_proof text[] := regexp_match(
            current_setting('finex.actor', true), '^([0-9]{1,10}):([0-9a-f]{64})$');
        v_key record;
    BEGIN
        SELECT inner_pad, outer_pad INTO v_key FROM finex_private.actor_key;
        IF v_proof IS NULL OR NOT FOUND THEN
            RETURN NULL;
        END IF;
        -- HMAC-SHA256. Hashing both sides again hides how many bytes were right.
        IF sha256(decode(v_proof[2], 'hex')) <> sha256(sha256(
            v_key.outer_pad || sha256(v_key.inner_pad || convert_to(
                'finex-actor:v1:' || pg_current_xact_id()::text || ':' || v_proof[1],
                'UTF8')))) THEN
            RETURN NULL;
        END IF;
        RETURN v_proof[1]::integer;
    END;
    $function$
"""

REVIEW_HOURS = """
    CREATE FUNCTION public.finex_api_review_attendance_hours(
        p_attendance_id integer, p_approved_hours numeric, p_reason text,
        p_expected_approved_at timestamptz, p_ip_address text
    ) RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
    AS $function$
    DECLARE
        v_actor integer := public.finex_verified_actor();
        v_hours numeric(8, 2) := p_approved_hours;
        v_record public.attendance_records;
        v_rate numeric;
    BEGIN
        SELECT * INTO v_record FROM public.attendance_records
        WHERE attendance_id = p_attendance_id;
        PERFORM 1 FROM public.users WHERE user_id IN (v_actor, v_record.user_id)
        ORDER BY user_id FOR NO KEY UPDATE;
        PERFORM 1 FROM public.users
        WHERE user_id = v_actor AND user_id <> v_record.user_id
          AND branch_id = v_record.branch_id AND role = 'manager'
          AND is_active AND NOT must_change_password;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Only another active manager of the branch can review attendance'
                USING ERRCODE = '42501';
        END IF;
        SELECT * INTO v_record FROM public.attendance_records
        WHERE attendance_id = p_attendance_id FOR UPDATE;

        IF p_expected_approved_at IS DISTINCT FROM v_record.approved_at THEN
            RAISE EXCEPTION 'The approval is not the one that the manager saw'
                USING ERRCODE = 'FX409';
        END IF;
        IF v_hours IS NULL OR v_hours = v_record.approved_hours THEN
            RAISE EXCEPTION 'New approved hours are required' USING ERRCODE = 'FX409';
        END IF;
        v_rate := coalesce(v_record.hourly_rate, (
            SELECT new_wage_ils FROM public.user_wage_history
            WHERE user_id = v_record.user_id AND effective_at <= v_record.checked_in_at
            ORDER BY effective_at DESC LIMIT 1));

        -- guard_attendance_record() checks the event, the hours and the wage.
        INSERT INTO public.user_audit_events
            (event_type, actor_user_id, target_user_id, branch_id, ip_address, created_at,
             changes)
        VALUES (
            CASE WHEN v_record.approved_hours IS NULL
                 THEN 'attendance_hours_approved' ELSE 'attendance_hours_modified' END,
            v_actor, v_record.user_id, v_record.branch_id, p_ip_address,
            transaction_timestamp(),
            jsonb_build_object(
                'attendance_id', p_attendance_id,
                'approved_hours', jsonb_build_object(
                    'old', v_record.approved_hours::text, 'new', v_hours::text),
                'pay_amount', jsonb_build_object(
                    'old', v_record.pay_amount::text,
                    'new', round(v_hours * v_rate, 2)::text),
                'hourly_rate', v_rate::text)
            || CASE WHEN v_record.approved_hours IS NULL THEN '{}'::jsonb
                    ELSE jsonb_build_object(
                        'reason', btrim(p_reason),
                        'previous_manager_id', v_record.approved_by_user_id) END);
        UPDATE public.attendance_records
        SET approved_hours = v_hours, approved_by_user_id = v_actor,
            approved_at = clock_timestamp()
        WHERE attendance_id = p_attendance_id;
    END;
    $function$
"""

CORRECT_TIMES = """
    CREATE FUNCTION public.finex_api_correct_attendance(
        p_attendance_id integer, p_checked_in_at timestamptz, p_checked_out_at timestamptz,
        p_reason text, p_ip_address text
    ) RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp
    SET timezone = 'UTC'
    AS $function$
    DECLARE
        v_actor integer := public.finex_verified_actor();
        v_record public.attendance_records;
        v_in timestamptz;
        v_out timestamptz;
        v_hours numeric;
    BEGIN
        SELECT * INTO v_record FROM public.attendance_records
        WHERE attendance_id = p_attendance_id;
        PERFORM 1 FROM public.users WHERE user_id IN (v_actor, v_record.user_id)
        ORDER BY user_id FOR NO KEY UPDATE;
        PERFORM 1 FROM public.users
        WHERE user_id = v_actor AND user_id <> v_record.user_id
          AND branch_id = v_record.branch_id AND role = 'manager'
          AND is_active AND NOT must_change_password;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Only another active manager of the branch can correct attendance'
                USING ERRCODE = '42501';
        END IF;
        SELECT * INTO v_record FROM public.attendance_records
        WHERE attendance_id = p_attendance_id FOR UPDATE;

        v_in := coalesce(p_checked_in_at, v_record.checked_in_at);
        v_out := coalesce(p_checked_out_at, v_record.checked_out_at);
        v_hours := round(extract(epoch FROM v_out - v_in) / 3600, 2);
        IF (v_in, v_out) IS NOT DISTINCT FROM
           (v_record.checked_in_at, v_record.checked_out_at) THEN
            RAISE EXCEPTION 'The corrected times equal the recorded ones'
                USING ERRCODE = 'FX409';
        END IF;
        -- An open session is closed only by a scan.
        IF v_record.status = 'open' THEN
            RAISE EXCEPTION 'The times of an open session cannot be corrected'
                USING ERRCODE = 'FX409';
        END IF;

        -- guard_attendance_record() checks the event and the times.
        INSERT INTO public.user_audit_events
            (event_type, actor_user_id, target_user_id, branch_id, ip_address, created_at,
             changes)
        VALUES (
            'attendance_time_corrected', v_actor, v_record.user_id, v_record.branch_id,
            p_ip_address, transaction_timestamp(),
            jsonb_build_object(
                'attendance_id', p_attendance_id,
                'checked_in_at', jsonb_build_object(
                    'old', v_record.checked_in_at, 'new', v_in),
                'checked_out_at', jsonb_build_object(
                    'old', v_record.checked_out_at, 'new', v_out),
                'actual_hours', jsonb_build_object(
                    'old', v_record.actual_hours::text, 'new', v_hours::text),
                'status', jsonb_build_object('old', v_record.status, 'new', 'closed'),
                'reason', btrim(p_reason)));
        UPDATE public.attendance_records
        SET checked_in_at = v_in, checked_out_at = v_out, actual_hours = v_hours
        WHERE attendance_id = p_attendance_id;
    END;
    $function$
"""

# Triggers run as their caller, so current_user tells the API account from the owner, who
# also runs the functions above.
_IF_OWNER_RETURN_NEW = """
        IF current_user = (SELECT pg_get_userbyid(relowner) FROM pg_class
                           WHERE oid = TG_RELID) THEN
            RETURN NEW;
        END IF;
"""

REQUIRE_VERIFIED_ACTOR = f"""
    CREATE FUNCTION public.require_verified_actor() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp
    AS $function$
    DECLARE
        v_named integer := to_jsonb(NEW) ->> TG_ARGV[0];
    BEGIN
        {_IF_OWNER_RETURN_NEW}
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

GUARD_WAGE = f"""
    CREATE FUNCTION public.guard_user_wage_history() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp
    AS $function$
    BEGIN
        {_IF_OWNER_RETURN_NEW}
        PERFORM 1
        FROM public.users a, public.users e
        WHERE a.user_id = public.finex_verified_actor()
          AND a.user_id = NEW.changed_by_user_id AND a.is_active
          AND e.user_id = NEW.user_id AND e.user_id <> a.user_id
          AND (a.role = 'manager' AND a.branch_id = e.branch_id
               -- The first entry of an account that someone else may open without a wage.
               OR NEW.new_wage_ils = 0 AND e.created_by_user_id = a.user_id
                  AND NOT EXISTS (SELECT 1 FROM public.user_wage_history h
                                  WHERE h.user_id = e.user_id));
        IF NOT FOUND THEN
            RAISE EXCEPTION 'Only another manager of the branch can set a wage'
                USING ERRCODE = '42501';
        END IF;
        IF abs(extract(epoch FROM NEW.effective_at - clock_timestamp())) > 60 THEN
            RAISE EXCEPTION 'A wage starts when it is set' USING ERRCODE = 'FX409';
        END IF;
        RETURN NEW;
    END;
    $function$
"""

GUARD_ACCOUNT = f"""
    CREATE FUNCTION public.guard_user_account() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp
    AS $function$
    DECLARE
        v_new jsonb := to_jsonb(NEW);
        v_old jsonb := '{{}}';
        v_actor public.users;
        v_manager boolean;
        v_grants boolean;
        v_password boolean;
    BEGIN
        {_IF_OWNER_RETURN_NEW}
        IF TG_OP = 'UPDATE' THEN
            v_old := to_jsonb(OLD);
        END IF;
        -- Who someone is and what they may do. Names and addresses are not protected here.
        IF NOT EXISTS (
            SELECT 1 FROM jsonb_each(v_new) n
            WHERE (n.key IN ('user_id', 'branch_id', 'role', 'is_active', 'password_hash',
                             'must_change_password', 'hourly_wage_ils', 'created_by_user_id')
                   OR n.key LIKE 'can\\_%')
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
                WHERE n.key LIKE 'can\\_%' AND n.value = 'true'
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
            WHERE (n.key = 'role' OR n.key LIKE 'can\\_%') AND n.value <> v_old -> n.key);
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

# trigger, table, events, function
TRIGGERS = (
    ("trg_require_verified_actor", "user_audit_events", "INSERT",
     "require_verified_actor('actor_user_id')"),
    ("trg_require_verified_actor", "auth_audit_events", "INSERT",
     "require_verified_actor('actor_user_id')"),
    ("trg_require_verified_actor", "user_branch_history", "INSERT",
     "require_verified_actor('changed_by_user_id')"),
    ("trg_guard_user_wage_history", "user_wage_history", "INSERT",
     "guard_user_wage_history()"),
    ("trg_guard_user_account", "users", "INSERT OR UPDATE", "guard_user_account()"),
)
API_FUNCTIONS = (
    "finex_verified_actor()",
    "finex_api_review_attendance_hours(integer, numeric, text, timestamptz, text)",
    "finex_api_correct_attendance(integer, timestamptz, timestamptz, text, text)",
)
TRIGGER_FUNCTIONS = (
    "require_verified_actor()", "guard_user_wage_history()", "guard_user_account()",
)
REVIEW_COLUMNS = "approved_hours, approved_by_user_id, approved_at, checked_in_at"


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
    op.execute("CREATE SCHEMA finex_private")
    op.execute("REVOKE ALL ON SCHEMA finex_private FROM PUBLIC")
    # The key itself is not needed: HMAC uses it only in these two forms.
    op.execute("""
        CREATE TABLE finex_private.actor_key (
            only_row boolean PRIMARY KEY DEFAULT true CHECK (only_row),
            inner_pad bytea NOT NULL CHECK (octet_length(inner_pad) = 64),
            outer_pad bytea NOT NULL CHECK (octet_length(outer_pad) = 64),
            installed_at timestamptz NOT NULL DEFAULT now()
        )
    """)
    op.execute("REVOKE ALL ON finex_private.actor_key FROM PUBLIC")
    _for_api_account("REVOKE ALL ON SCHEMA finex_private FROM finex_app")

    _replace_guard(GUARD)
    for function in (VERIFIED_ACTOR, REVIEW_HOURS, CORRECT_TIMES, REQUIRE_VERIFIED_ACTOR,
                     GUARD_WAGE, GUARD_ACCOUNT):
        op.execute(function)
    for signature in API_FUNCTIONS + TRIGGER_FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION public.{signature} FROM PUBLIC")
    for signature in API_FUNCTIONS:
        _for_api_account(f"GRANT EXECUTE ON FUNCTION public.{signature} TO finex_app")
    for name, table, events, function in TRIGGERS:
        op.execute(f"CREATE TRIGGER {name} BEFORE {events} ON public.{table}"
                   f" FOR EACH ROW EXECUTE FUNCTION public.{function}")
    _for_api_account(
        f"REVOKE UPDATE ({REVIEW_COLUMNS}) ON public.attendance_records FROM finex_app")


def downgrade() -> None:
    _for_api_account(
        f"GRANT UPDATE ({REVIEW_COLUMNS}) ON public.attendance_records TO finex_app")
    for name, table, _, _ in TRIGGERS:
        op.execute(f"DROP TRIGGER {name} ON public.{table}")
    for signature in TRIGGER_FUNCTIONS + API_FUNCTIONS[::-1]:
        op.execute(f"DROP FUNCTION public.{signature}")
    _replace_guard(PREVIOUS_GUARD)
    op.execute("DROP TABLE finex_private.actor_key")
    op.execute("DROP SCHEMA finex_private")
