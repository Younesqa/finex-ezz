"""The managers of the receiving branch are told of a new employee transfer request

Until now only the decision of a request wrote notifications (c3d9e5a7f148), so a request
waited until somebody happened to open the list. A new trigger tells every active manager of
the receiving branch, with the type employee_transfer_request and one more fixed text. Like
the others it names nobody; action_id leads to the request.

Only notifications are concerned: one trigger, its function, the list of texts and the check
of the types. No rule about requests, no other table and nothing financial is changed.
Requests that already wait are not announced.

Downgrade deletes the notifications of the new type and restores the texts and the check.

Revision ID: f4b9d2e6a815
Revises: a7c4e1f9b268
Create Date: 2026-12-25
"""
import importlib.util
from pathlib import Path
from typing import Sequence, Union

from alembic import op


revision: str = "f4b9d2e6a815"
down_revision: Union[str, Sequence[str], None] = "a7c4e1f9b268"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


NEW_TYPE = "employee_transfer_request"

FIRST_TEXT = "            ('transfer_approved',"
NEW_TEXT = """            ('transfer_requested', 'طلب نقل موظف إلى فرعك',
             'يطلب فرع آخر نقل موظف إلى فرعك. افتح الطلب لمراجعته.'),
"""

NOTIFY = f"""
    CREATE FUNCTION finex_private.notify_employee_transfer_request() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    BEGIN
        PERFORM finex_private.add_notifications(
            finex_private.managers_to_notify(NEW.to_branch_id, NEW.requested_by_user_id),
            true, '{NEW_TYPE}', 'employee_transfer_request:' || NEW.request_id,
            'transfer_requested', 'employee_transfer', NEW.request_id);
        RETURN NULL;
    END;
    $function$
"""


def _earlier(name: str):
    """An earlier migration, for the exact definitions that it made."""
    path = next(Path(__file__).parent.glob(f"{name}_*.py"))
    spec = importlib.util.spec_from_file_location(f"finex_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _set_texts(new: bool) -> None:
    function = _earlier("c3d9e5a7f148").TEXT.replace(
        "CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
    if new:
        if function.count(FIRST_TEXT) != 1:
            raise RuntimeError("c3d9e5a7f148 has other texts than expected")
        function = function.replace(FIRST_TEXT, NEW_TEXT + FIRST_TEXT)
    op.execute(function)


def _set_types(*added: str) -> None:
    first = _earlier("b7e2d9f4c581")
    types = ", ".join(f"'{name}'" for name in (*first.OLD_TYPES, *first.NEW_TYPES, *added))
    op.execute(f"""
        ALTER TABLE public.notifications
            DROP CONSTRAINT notifications_notification_type_check,
            ADD CONSTRAINT notifications_notification_type_check
                CHECK (notification_type IN ({types}))
    """)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    _set_types(NEW_TYPE)
    _set_texts(new=True)
    op.execute(NOTIFY)
    op.execute("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA finex_private FROM PUBLIC")
    op.execute("""
        CREATE TRIGGER trg_notify_employee_transfer_request
        AFTER INSERT ON public.employee_transfer_requests FOR EACH ROW
        WHEN (NEW.status = 'pending')
        EXECUTE FUNCTION finex_private.notify_employee_transfer_request()
    """)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    op.execute("DROP TRIGGER trg_notify_employee_transfer_request"
               " ON public.employee_transfer_requests")
    op.execute("DROP FUNCTION finex_private.notify_employee_transfer_request()")
    op.execute(f"DELETE FROM public.notifications WHERE notification_type = '{NEW_TYPE}'")
    _set_texts(new=False)
    _set_types()
