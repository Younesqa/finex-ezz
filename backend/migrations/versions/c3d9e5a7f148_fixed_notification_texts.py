"""Notifications hold fixed texts only

The triggers of b7e2d9f4c581 copied the reason of a payout request into the notification,
and named transfers, employees, branches and hours. A reason is free text and may name a
customer, a phone or a document. Now finex_private.notification_text() has one fixed title
and message for each event, and add_notifications() takes the name of a text instead of a
text, so that no trigger can store anything else. action_type and action_id lead to the
record, where whoever may read it finds the reason and all details.

Notifications that exist get the fixed text of their event. Their recipients, time, read
state and action stay. Requests, decisions and audit events keep their reasons; neither
they nor any rule about them is touched.

Downgrade restores the functions of b7e2d9f4c581. The texts that were replaced are gone on
purpose and do not come back.

Revision ID: c3d9e5a7f148
Revises: b7e2d9f4c581
Create Date: 2026-12-24
"""
import importlib.util
from pathlib import Path
from typing import Sequence, Union

from alembic import op


revision: str = "c3d9e5a7f148"
down_revision: Union[str, Sequence[str], None] = "b7e2d9f4c581"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


TYPES = """'payout_request', 'payout_decision', 'employee_transfer_result',
    'attendance_review', 'attendance_decision', 'password_reset_request'"""

TEXT = """
    CREATE FUNCTION finex_private.notification_text(
        p_text text, OUT title text, OUT message text
    )
    LANGUAGE plpgsql IMMUTABLE SET search_path = pg_catalog, pg_temp
    AS $function$
    BEGIN
        SELECT t.title, t.message INTO title, message FROM (VALUES
            ('payout_requested', 'طلب موافقة على صرف حوالة',
             'يطلب فرع آخر صرف حوالة بدلاً من فرعك. افتح الطلب لمراجعته.'),
            ('payout_approved', 'تمت الموافقة على صرف الحوالة',
             'وافق فرع الاستلام على طلبك. افتح الطلب لمتابعة الصرف.'),
            ('payout_rejected', 'رُفض طلب صرف الحوالة',
             'رفض فرع الاستلام طلبك. افتح الطلب لمعرفة السبب.'),
            ('transfer_approved', 'تمت الموافقة على طلب النقل',
             'تمت الموافقة على طلب نقل موظف يخصك.'),
            ('transfer_rejected', 'رُفض طلب النقل', 'رُفض طلب نقل موظف يخصك.'),
            ('transfer_cancelled', 'أُلغي طلب النقل', 'أُلغي طلب نقل موظف يخصك.'),
            ('transfer_invalid', 'أُغلق طلب النقل لأنه لم يعد صالحاً',
             'أُغلق طلب نقل موظف يخصك دون تنفيذه.'),
            ('attendance_overdue', 'دوام يحتاج مراجعة',
             'لم يسجّل أحد موظفي فرعك انصرافه. افتح الحضور لمراجعته.'),
            ('attendance_corrected', 'صُحّحت أوقات دوامك',
             'صحّح المدير أوقات أحد أيام دوامك. افتح دوامك لعرضها.'),
            ('attendance_approved', 'اعتُمدت ساعات دوامك',
             'اعتمد المدير ساعات أحد أيام دوامك. افتح دوامك لعرضها.'),
            ('attendance_changed', 'عُدّلت ساعات دوامك المعتمدة',
             'عدّل المدير ساعات معتمدة في دوامك. افتح دوامك لعرضها.'),
            ('password_reset_requested', 'طلب إعادة تعيين كلمة مرور',
             'طلب أحد موظفي فرعك إعادة تعيين كلمة مروره. افتح الطلبات لمعالجته.')
        ) t (name, title, message) WHERE t.name = p_text;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'No notification text named %', p_text;
        END IF;
    END;
    $function$
"""

ADD = """
    CREATE FUNCTION finex_private.add_notifications(
        p_users integer[], p_for_managers boolean, p_type text, p_key text, p_text text,
        p_action_type text, p_action_id integer
    ) RETURNS void
    LANGUAGE sql SET search_path = pg_catalog, pg_temp
    AS $function$
        INSERT INTO public.notifications
            (user_id, branch_id, for_managers, notification_type, event_key, title, message,
             action_type, action_id, created_at)
        SELECT u.user_id, u.branch_id, p_for_managers, p_type, p_key, t.title, t.message,
               p_action_type, p_action_id, clock_timestamp()
        FROM public.users u, finex_private.notification_text(p_text) t
        WHERE u.user_id = ANY (p_users) AND u.is_active
        ORDER BY u.user_id
        ON CONFLICT (user_id, event_key) DO NOTHING
    $function$
"""

PAYOUT = """
    CREATE OR REPLACE FUNCTION finex_private.notify_payout_authorization() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    BEGIN
        IF NEW.status = 'pending' THEN
            PERFORM finex_private.add_notifications(
                finex_private.managers_to_notify(
                    NEW.receiving_branch_id, NEW.requested_by_user_id),
                true, 'payout_request', 'payout_request:' || NEW.authorization_id,
                'payout_requested', 'payout_authorization', NEW.authorization_id);
        ELSE
            PERFORM finex_private.add_notifications(
                -- Not somebody who left the branch that asked.
                ARRAY(SELECT user_id FROM public.users
                      WHERE user_id = NEW.requested_by_user_id
                        AND branch_id = NEW.payout_branch_id),
                false, 'payout_decision',
                format('payout_decision:%s:%s', NEW.authorization_id, NEW.status),
                'payout_' || NEW.status, 'payout_authorization', NEW.authorization_id);
        END IF;
        RETURN NULL;
    END;
    $function$
"""

EMPLOYEE_TRANSFER = """
    CREATE OR REPLACE FUNCTION finex_private.notify_employee_transfer() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    DECLARE
        v_key text := format('employee_transfer:%s:%s', NEW.request_id, NEW.status);
        v_text text := 'transfer_' || NEW.status;
    BEGIN
        PERFORM finex_private.add_notifications(
            ARRAY[NEW.user_id], false, 'employee_transfer_result', v_key, v_text,
            'employee_transfer', NEW.request_id);
        PERFORM finex_private.add_notifications(
            ARRAY(SELECT user_id FROM public.users
                  WHERE user_id = NEW.requested_by_user_id
                    AND user_id IS DISTINCT FROM NEW.decided_by_user_id
                    AND role = 'manager' AND branch_id = NEW.from_branch_id),
            true, 'employee_transfer_result', v_key, v_text,
            'employee_transfer', NEW.request_id);
        IF NEW.status = 'cancelled' THEN
            PERFORM finex_private.add_notifications(
                finex_private.managers_to_notify(NEW.to_branch_id, NEW.decided_by_user_id),
                true, 'employee_transfer_result', v_key, v_text,
                'employee_transfer', NEW.request_id);
        END IF;
        RETURN NULL;
    END;
    $function$
"""

ATTENDANCE = """
    CREATE OR REPLACE FUNCTION finex_private.notify_attendance() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    BEGIN
        IF NEW.status = 'needs_review' AND OLD.status <> 'needs_review' THEN
            PERFORM finex_private.add_notifications(
                finex_private.managers_to_notify(NEW.branch_id, NEW.user_id),
                true, 'attendance_review', 'attendance_review:' || NEW.attendance_id,
                'attendance_overdue', 'attendance', NEW.attendance_id);
        END IF;
        IF OLD.status <> 'open' AND (NEW.checked_in_at, NEW.checked_out_at)
                                    IS DISTINCT FROM (OLD.checked_in_at, OLD.checked_out_at)
        THEN
            PERFORM finex_private.add_notifications(
                ARRAY[NEW.user_id], false, 'attendance_decision',
                format('attendance_times:%s:%s', NEW.attendance_id, pg_current_xact_id()),
                'attendance_corrected', 'attendance', NEW.attendance_id);
        END IF;
        IF NEW.approved_hours IS DISTINCT FROM OLD.approved_hours
           AND NEW.approved_hours IS NOT NULL THEN
            PERFORM finex_private.add_notifications(
                ARRAY[NEW.user_id], false, 'attendance_decision',
                format('attendance_hours:%s:%s', NEW.attendance_id, pg_current_xact_id()),
                CASE WHEN OLD.approved_hours IS NULL THEN 'attendance_approved'
                     ELSE 'attendance_changed' END,
                'attendance', NEW.attendance_id);
        END IF;
        RETURN NULL;
    END;
    $function$
"""

PASSWORD_RESET = """
    CREATE OR REPLACE FUNCTION finex_private.notify_password_reset_request() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    BEGIN
        PERFORM finex_private.add_notifications(
            finex_private.managers_to_notify(NEW.branch_id, NEW.user_id),
            true, 'password_reset_request', 'password_reset_request:' || NEW.request_id,
            'password_reset_requested', 'password_reset_request', NEW.request_id);
        RETURN NULL;
    END;
    $function$
"""

# The key of the event says which text it is; only the hours need the old title.
REPLACE_OLD_TEXTS = f"""
    UPDATE public.notifications n SET title = t.title, message = t.message
    FROM public.notifications o
    CROSS JOIN LATERAL finex_private.notification_text(CASE o.notification_type
        WHEN 'payout_request' THEN 'payout_requested'
        WHEN 'payout_decision' THEN 'payout_' || split_part(o.event_key, ':', 3)
        WHEN 'employee_transfer_result' THEN 'transfer_' || split_part(o.event_key, ':', 3)
        WHEN 'attendance_review' THEN 'attendance_overdue'
        WHEN 'password_reset_request' THEN 'password_reset_requested'
        ELSE CASE WHEN o.event_key LIKE 'attendance_times:%' THEN 'attendance_corrected'
                  WHEN o.title = 'عُدّلت ساعات دوامك المعتمدة' THEN 'attendance_changed'
                  ELSE 'attendance_approved' END END) t
    WHERE o.notification_id = n.notification_id AND o.notification_type IN ({TYPES})
"""

VERIFY = f"""
    DO $do$ BEGIN
        IF EXISTS (
            SELECT 1 FROM public.notifications n WHERE n.notification_type IN ({TYPES})
              AND NOT EXISTS (
                SELECT 1 FROM unnest(ARRAY[
                    'payout_requested', 'payout_approved', 'payout_rejected',
                    'transfer_approved', 'transfer_rejected', 'transfer_cancelled',
                    'transfer_invalid', 'attendance_overdue', 'attendance_corrected',
                    'attendance_approved', 'attendance_changed',
                    'password_reset_requested']) k,
                    LATERAL finex_private.notification_text(k) t
                WHERE (t.title, t.message) = (n.title, n.message))) THEN
            RAISE EXCEPTION 'upgrade refused: a notification still holds another text';
        END IF;
    END $do$
"""

OLD_ADD = """finex_private.add_notifications(integer[], boolean, text, text, text, text,
    text, integer)"""
NEW_ADD = "finex_private.add_notifications(integer[], boolean, text, text, text, text, integer)"


def _previous():
    """The functions as b7e2d9f4c581 creates them."""
    path = Path(__file__).with_name("b7e2d9f4c581_notifications.py")
    spec = importlib.util.spec_from_file_location("finex_b7e2d9f4c581", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    # No event may store an old text after the old texts were replaced.
    op.execute("LOCK TABLE public.notifications IN SHARE ROW EXCLUSIVE MODE")
    for function in (TEXT, ADD, PAYOUT, EMPLOYEE_TRANSFER, ATTENDANCE, PASSWORD_RESET):
        op.execute(function)
    op.execute(f"DROP FUNCTION {OLD_ADD}")
    op.execute("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA finex_private FROM PUBLIC")
    op.execute(REPLACE_OLD_TEXTS)
    op.execute(VERIFY)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    previous = _previous()
    op.execute(previous.ADD)
    for function in (previous.PAYOUT, previous.EMPLOYEE_TRANSFER, previous.ATTENDANCE,
                     previous.PASSWORD_RESET):
        op.execute(function.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1))
    op.execute(f"DROP FUNCTION {NEW_ADD}")
    op.execute("DROP FUNCTION finex_private.notification_text(text)")
    op.execute("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA finex_private FROM PUBLIC")
