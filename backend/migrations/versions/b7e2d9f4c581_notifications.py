"""Notifications of real events, written with the event and read only by their user

The table notifications existed, but nothing wrote or read it. Now triggers write one row
per recipient in the transaction of the event itself, so a notification exists exactly if
its event does, whatever happens to its delivery:
- payout_request: another branch asks to pay a transfer; to the managers of its receiving
  branch;
- payout_decision: that request was approved or rejected; to whoever asked;
- employee_transfer_result: a request to move an employee was decided, cancelled or closed;
  to the employee, to the manager who asked, and after a cancellation to the managers who
  would have decided;
- attendance_review: a session without check-out; to the managers of its branch;
- attendance_decision: hours approved or changed, or times corrected; to the employee;
- password_reset_request: to the managers of the employee's branch.
Whoever caused an event is not told about it. (user_id, event_key) is unique, so that no
event is told twice. The payout of a transfer writes no notification.

A row belongs to its user in the branch that the user had. The policies show it only to the
verified actor, only while they are in that branch, and those for managers only while they
are one. The API account may change nothing but the read state.

branch_id has no foreign key on purpose: its lock on the branch would come after the locks
on users, while issuing a transfer takes them the other way round.

Rows that exist stay, for their user in the present branch. Downgrade deletes the
notifications of the types above; the events themselves are recorded in their own tables.

Revision ID: b7e2d9f4c581
Revises: a4d8e2c6b193
Create Date: 2026-12-24
"""
from typing import Sequence, Union

from alembic import op


revision: str = "b7e2d9f4c581"
down_revision: Union[str, Sequence[str], None] = "a4d8e2c6b193"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


OLD_TYPES = ("general", "approval_request", "approval_result", "ai_alert", "system")
NEW_TYPES = ("payout_request", "payout_decision", "employee_transfer_result",
             "attendance_review", "attendance_decision", "password_reset_request")

ADD = """
    CREATE FUNCTION finex_private.add_notifications(
        p_users integer[], p_for_managers boolean, p_type text, p_key text, p_title text,
        p_message text, p_action_type text, p_action_id integer
    ) RETURNS void
    LANGUAGE sql SET search_path = pg_catalog, pg_temp
    AS $function$
        INSERT INTO public.notifications
            (user_id, branch_id, for_managers, notification_type, event_key, title, message,
             action_type, action_id, created_at)
        SELECT u.user_id, u.branch_id, p_for_managers, p_type, p_key, p_title, p_message,
               p_action_type, p_action_id, clock_timestamp()
        FROM public.users u
        WHERE u.user_id = ANY (p_users) AND u.is_active
        ORDER BY u.user_id
        ON CONFLICT (user_id, event_key) DO NOTHING
    $function$
"""

MANAGERS = """
    CREATE FUNCTION finex_private.managers_to_notify(p_branch_id integer, p_except integer)
    RETURNS integer[]
    LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp
    AS $function$
        SELECT array_agg(u.user_id) FROM public.users u
        WHERE u.branch_id = p_branch_id AND u.role = 'manager' AND u.is_active
          AND u.user_id IS DISTINCT FROM p_except
    $function$
"""

PAYOUT = """
    CREATE FUNCTION finex_private.notify_payout_authorization() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    DECLARE
        v_reference text := (SELECT transfer_reference FROM public.transactions
                             WHERE transaction_id = NEW.transaction_id);
        v_branch text := (SELECT branch_name FROM public.branches WHERE branch_id =
            CASE NEW.status WHEN 'pending' THEN NEW.payout_branch_id
                            ELSE NEW.receiving_branch_id END);
    BEGIN
        IF NEW.status = 'pending' THEN
            PERFORM finex_private.add_notifications(
                finex_private.managers_to_notify(
                    NEW.receiving_branch_id, NEW.requested_by_user_id),
                true, 'payout_request', 'payout_request:' || NEW.authorization_id,
                'طلب موافقة على صرف حوالة',
                format('يطلب فرع %s صرف الحوالة %s. السبب: %s',
                       v_branch, v_reference, NEW.reason),
                'payout_authorization', NEW.authorization_id);
        ELSE
            PERFORM finex_private.add_notifications(
                -- Not somebody who left the branch that asked.
                ARRAY(SELECT user_id FROM public.users
                      WHERE user_id = NEW.requested_by_user_id
                        AND branch_id = NEW.payout_branch_id),
                false, 'payout_decision',
                format('payout_decision:%s:%s', NEW.authorization_id, NEW.status),
                CASE NEW.status WHEN 'approved' THEN 'تمت الموافقة على صرف الحوالة'
                                ELSE 'رُفض طلب صرف الحوالة' END,
                CASE NEW.status
                    WHEN 'approved' THEN format(
                        'وافق فرع %s على صرف الحوالة %s في فرعك مرة واحدة خلال 24 ساعة.',
                        v_branch, v_reference)
                    ELSE format('رفض فرع %s صرف الحوالة %s في فرعك. السبب: %s',
                                v_branch, v_reference, NEW.decision_reason) END,
                'payout_authorization', NEW.authorization_id);
        END IF;
        RETURN NULL;
    END;
    $function$
"""

EMPLOYEE_TRANSFER = """
    CREATE FUNCTION finex_private.notify_employee_transfer() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    DECLARE
        v_key text := format('employee_transfer:%s:%s', NEW.request_id, NEW.status);
        v_name text := (SELECT full_name FROM public.users WHERE user_id = NEW.user_id);
        v_route text := (SELECT format('من فرع %s إلى فرع %s', f.branch_name, t.branch_name)
                         FROM public.branches f, public.branches t
                         WHERE f.branch_id = NEW.from_branch_id
                           AND t.branch_id = NEW.to_branch_id);
        v_title text := CASE NEW.status
            WHEN 'approved' THEN 'تمت الموافقة على طلب النقل'
            WHEN 'rejected' THEN 'رُفض طلب النقل'
            WHEN 'cancelled' THEN 'أُلغي طلب النقل'
            ELSE 'أُغلق طلب النقل لأنه لم يعد صالحاً' END;
        v_message text := format('طلب نقل الموظف %s %s.', v_name, v_route);
    BEGIN
        PERFORM finex_private.add_notifications(
            ARRAY[NEW.user_id], false, 'employee_transfer_result', v_key, v_title,
            format('طلب نقلك %s.', v_route), 'employee_transfer', NEW.request_id);
        PERFORM finex_private.add_notifications(
            ARRAY(SELECT user_id FROM public.users
                  WHERE user_id = NEW.requested_by_user_id
                    AND user_id IS DISTINCT FROM NEW.decided_by_user_id
                    AND role = 'manager' AND branch_id = NEW.from_branch_id),
            true, 'employee_transfer_result', v_key, v_title, v_message,
            'employee_transfer', NEW.request_id);
        IF NEW.status = 'cancelled' THEN
            PERFORM finex_private.add_notifications(
                finex_private.managers_to_notify(NEW.to_branch_id, NEW.decided_by_user_id),
                true, 'employee_transfer_result', v_key, v_title, v_message,
                'employee_transfer', NEW.request_id);
        END IF;
        RETURN NULL;
    END;
    $function$
"""

ATTENDANCE = """
    CREATE FUNCTION finex_private.notify_attendance() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    DECLARE
        v_day text := to_char(NEW.checked_in_at AT TIME ZONE 'Asia/Hebron', 'YYYY-MM-DD');
    BEGIN
        IF NEW.status = 'needs_review' AND OLD.status <> 'needs_review' THEN
            PERFORM finex_private.add_notifications(
                finex_private.managers_to_notify(NEW.branch_id, NEW.user_id),
                true, 'attendance_review', 'attendance_review:' || NEW.attendance_id,
                'دوام يحتاج مراجعة',
                format('لم يسجّل الموظف %s انصرافه من دوام يوم %s.',
                       (SELECT full_name FROM public.users WHERE user_id = NEW.user_id),
                       v_day),
                'attendance', NEW.attendance_id);
        END IF;
        IF OLD.status <> 'open' AND (NEW.checked_in_at, NEW.checked_out_at)
                                    IS DISTINCT FROM (OLD.checked_in_at, OLD.checked_out_at)
        THEN
            PERFORM finex_private.add_notifications(
                ARRAY[NEW.user_id], false, 'attendance_decision',
                format('attendance_times:%s:%s', NEW.attendance_id, pg_current_xact_id()),
                'صُحّحت أوقات دوامك',
                format('صحّح المدير أوقات دوام يوم %s، وأصبحت الساعات المسجلة %s.',
                       v_day, NEW.actual_hours),
                'attendance', NEW.attendance_id);
        END IF;
        IF NEW.approved_hours IS DISTINCT FROM OLD.approved_hours
           AND NEW.approved_hours IS NOT NULL THEN
            PERFORM finex_private.add_notifications(
                ARRAY[NEW.user_id], false, 'attendance_decision',
                format('attendance_hours:%s:%s', NEW.attendance_id, pg_current_xact_id()),
                CASE WHEN OLD.approved_hours IS NULL THEN 'اعتُمدت ساعات دوامك'
                     ELSE 'عُدّلت ساعات دوامك المعتمدة' END,
                format('الساعات المعتمدة لدوام يوم %s: %s.', v_day, NEW.approved_hours),
                'attendance', NEW.attendance_id);
        END IF;
        RETURN NULL;
    END;
    $function$
"""

PASSWORD_RESET = """
    CREATE FUNCTION finex_private.notify_password_reset_request() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    BEGIN
        PERFORM finex_private.add_notifications(
            finex_private.managers_to_notify(NEW.branch_id, NEW.user_id),
            true, 'password_reset_request', 'password_reset_request:' || NEW.request_id,
            'طلب إعادة تعيين كلمة مرور',
            format('طلب الموظف %s إعادة تعيين كلمة مروره.',
                   (SELECT full_name FROM public.users WHERE user_id = NEW.user_id)),
            'password_reset_request', NEW.request_id);
        RETURN NULL;
    END;
    $function$
"""

# (name, table, event, function). A payout only ever sets 'used', 'expired' or 'invalid'.
TRIGGERS = (
    ("trg_notify_payout_request", "payout_authorizations",
     "AFTER INSERT ON public.payout_authorizations FOR EACH ROW",
     "notify_payout_authorization"),
    ("trg_notify_payout_decision", "payout_authorizations",
     "AFTER UPDATE ON public.payout_authorizations FOR EACH ROW"
     " WHEN (OLD.status = 'pending' AND NEW.status IN ('approved', 'rejected'))",
     "notify_payout_authorization"),
    ("trg_notify_employee_transfer", "employee_transfer_requests",
     "AFTER UPDATE ON public.employee_transfer_requests FOR EACH ROW"
     " WHEN (OLD.status = 'pending' AND NEW.status <> 'pending')",
     "notify_employee_transfer"),
    ("trg_notify_attendance", "attendance_records",
     "AFTER UPDATE ON public.attendance_records FOR EACH ROW", "notify_attendance"),
    ("trg_notify_password_reset_request", "password_reset_requests",
     "AFTER INSERT ON public.password_reset_requests FOR EACH ROW"
     " WHEN (NEW.status = 'pending')", "notify_password_reset_request"),
)

VISIBLE = """
    user_id = (SELECT public.finex_verified_actor())
    AND branch_id = (SELECT public.finex_actor_branch())
    AND (NOT for_managers OR (SELECT public.finex_actor_is_manager()))
"""

IS_MANAGER = """
    CREATE FUNCTION public.finex_actor_is_manager() RETURNS boolean
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
        SELECT EXISTS (SELECT 1 FROM public.users u
                       WHERE u.user_id = public.finex_verified_actor()
                         AND u.role = 'manager' AND u.is_active)
    $function$
"""


def _types(*types: str) -> str:
    return ", ".join(f"'{name}'" for name in types)


def _for_api_account(*statements: str) -> None:
    body = ";\n".join(statements)
    op.execute(f"""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finex_app') THEN
                {body};
            END IF;
        END $$
    """)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    op.execute("""
        ALTER TABLE public.notifications
            ADD COLUMN branch_id integer,
            ADD COLUMN for_managers boolean NOT NULL DEFAULT false,
            ADD COLUMN event_key varchar(100),
            ADD COLUMN action_type varchar(30),
            ADD COLUMN action_id integer
    """)
    op.execute("""
        UPDATE public.notifications n
        SET branch_id = u.branch_id, event_key = 'earlier:' || n.notification_id
        FROM public.users u WHERE u.user_id = n.user_id
    """)
    op.execute(f"""
        ALTER TABLE public.notifications
            ALTER COLUMN branch_id SET NOT NULL,
            ALTER COLUMN event_key SET NOT NULL,
            ADD CONSTRAINT uq_notifications_event UNIQUE (user_id, event_key),
            ADD CONSTRAINT ck_notifications_action
                CHECK ((action_type IS NULL) = (action_id IS NULL)),
            DROP CONSTRAINT notifications_notification_type_check,
            ADD CONSTRAINT notifications_notification_type_check
                CHECK (notification_type IN ({_types(*OLD_TYPES, *NEW_TYPES)}))
    """)
    op.execute("CREATE INDEX ix_notifications_user"
               " ON public.notifications (user_id, notification_id DESC)")
    op.execute("CREATE INDEX ix_notifications_unread"
               " ON public.notifications (user_id) WHERE NOT is_read")

    for function in (ADD, MANAGERS, PAYOUT, EMPLOYEE_TRANSFER, ATTENDANCE, PASSWORD_RESET,
                     IS_MANAGER):
        op.execute(function)
    op.execute("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA finex_private FROM PUBLIC")
    op.execute("REVOKE ALL ON FUNCTION public.finex_actor_is_manager() FROM PUBLIC")
    for name, _table, event, function in TRIGGERS:
        op.execute(f"CREATE TRIGGER {name} {event}"
                   f" EXECUTE FUNCTION finex_private.{function}()")

    op.execute(f"CREATE POLICY own_select ON public.notifications FOR SELECT"
               f" USING ({VISIBLE})")
    op.execute(f"CREATE POLICY own_update ON public.notifications FOR UPDATE"
               f" USING ({VISIBLE}) WITH CHECK ({VISIBLE})")
    op.execute("ALTER TABLE public.notifications ENABLE ROW LEVEL SECURITY,"
               " FORCE ROW LEVEL SECURITY")
    op.execute("REVOKE ALL ON public.notifications FROM PUBLIC")
    _for_api_account(
        "REVOKE ALL ON public.notifications FROM finex_app",
        "GRANT SELECT, UPDATE (is_read, read_at) ON public.notifications TO finex_app",
        "GRANT EXECUTE ON FUNCTION public.finex_actor_is_manager() TO finex_app",
    )


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    for name, table, _event, _function in TRIGGERS:
        op.execute(f"DROP TRIGGER {name} ON public.{table}")
    for policy in ("own_select", "own_update"):
        op.execute(f"DROP POLICY {policy} ON public.notifications")
    op.execute("ALTER TABLE public.notifications NO FORCE ROW LEVEL SECURITY,"
               " DISABLE ROW LEVEL SECURITY")
    for signature in (
        "finex_private.notify_payout_authorization()",
        "finex_private.notify_employee_transfer()",
        "finex_private.notify_attendance()",
        "finex_private.notify_password_reset_request()",
        "finex_private.managers_to_notify(integer, integer)",
        "finex_private.add_notifications(integer[], boolean, text, text, text, text, text,"
        " integer)",
        "public.finex_actor_is_manager()",
    ):
        op.execute(f"DROP FUNCTION {signature}")
    op.execute("DELETE FROM public.notifications"
               f" WHERE notification_type IN ({_types(*NEW_TYPES)})")
    # Spelled as the baseline spells it, so that the schema is the same again.
    old_types = ", ".join(f"('{name}'::character varying)::text" for name in OLD_TYPES)
    op.execute("DROP INDEX public.ix_notifications_user, public.ix_notifications_unread")
    op.execute(f"""
        ALTER TABLE public.notifications
            DROP CONSTRAINT uq_notifications_event,
            DROP CONSTRAINT ck_notifications_action,
            DROP CONSTRAINT notifications_notification_type_check,
            ADD CONSTRAINT notifications_notification_type_check
                CHECK (notification_type::text = ANY (ARRAY[{old_types}])),
            DROP COLUMN branch_id, DROP COLUMN for_managers, DROP COLUMN event_key,
            DROP COLUMN action_type, DROP COLUMN action_id
    """)
    _for_api_account(
        "REVOKE ALL ON public.notifications FROM finex_app",
        "GRANT SELECT ON public.notifications TO finex_app",
    )
