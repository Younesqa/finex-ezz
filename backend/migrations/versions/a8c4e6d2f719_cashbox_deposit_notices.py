"""An employee is told when somebody puts money into their cashbox

A manager, or an employee who manages cashboxes, can deposit owner capital directly into the
cashbox of another employee. The owner of the cashbox now gets a notification (type
cashbox_deposit). Like those of the vault it names the amount, but no person. It is stored
together with the deposit, so there is never one without the other, and a repeated request
makes no second one.

There is none for a deposit into the own cashbox or into the vault. Money from the vault is
not touched here: its requester is already told about the decision.

Downgrade deletes these notifications.

Revision ID: a8c4e6d2f719
Revises: f5d2b8c6a397
Create Date: 2027-01-02
"""
import importlib.util
from pathlib import Path
from typing import Sequence, Union

from alembic import op


revision: str = "a8c4e6d2f719"
down_revision: Union[str, Sequence[str], None] = "f5d2b8c6a397"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


NEW_TYPE = "cashbox_deposit"

NOTIFY = """
    CREATE FUNCTION finex_private.notify_cashbox_deposit(p_movement_id integer) RETURNS void
    LANGUAGE sql SET search_path = pg_catalog, pg_temp
    AS $function$
        INSERT INTO public.notifications
            (user_id, branch_id, for_managers, notification_type, event_key, title, message,
             action_type, action_id, created_at)
        SELECT u.user_id, u.branch_id, false, 'cashbox_deposit',
               'cashbox_deposit:' || t.cashbox_transaction_id, 'أُضيف رصيد إلى صندوقك',
               format('أُضيف مبلغ %s %s إلى صندوقك. افتح صندوقك لعرض رصيده.',
                      to_char(t.amount, 'FM999,999,999,999,999,990.00'), c.currency_code),
               'cashbox', b.cashbox_id, clock_timestamp()
        FROM public.cashbox_transactions t
        JOIN public.cashboxes b ON b.cashbox_id = t.cashbox_id
        JOIN public.currencies c ON c.currency_id = b.currency_id
        -- The vault belongs to nobody.
        JOIN public.users u ON u.user_id = b.user_id AND u.is_active
        WHERE t.cashbox_transaction_id = p_movement_id AND u.user_id <> t.user_id
        ON CONFLICT (user_id, event_key) DO NOTHING
    $function$
"""

FUNCTION = "finex_api_deposit_owner_capital"
OLD = "            o_already_processed := false;"
NEW = "            PERFORM finex_private.notify_cashbox_deposit(o_movement_id);\n" + OLD


def _earlier(name: str):
    path = next(Path(__file__).parent.glob(f"{name}_*.py"))
    spec = importlib.util.spec_from_file_location(f"finex_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _edit_deposit(old: str, new: str) -> None:
    """CREATE OR REPLACE keeps the owner, the grants and SECURITY DEFINER."""
    helpers = _earlier("c5e1f8a2d394")
    helpers._run(helpers._swap(helpers._definition(FUNCTION), old, new, FUNCTION))


def _set_types(*added: str) -> None:
    closings = _earlier("f3b6d8a1c470")
    closings._set_types(*closings.NEW_TYPES, *added)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    _set_types(NEW_TYPE)
    op.get_bind().exec_driver_sql(NOTIFY.replace("%", "%%"))
    _edit_deposit(OLD, NEW)
    op.execute("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA finex_private FROM PUBLIC")


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    _edit_deposit(NEW, OLD)
    op.execute("DROP FUNCTION finex_private.notify_cashbox_deposit(integer)")
    op.execute(f"DELETE FROM public.notifications WHERE notification_type = '{NEW_TYPE}'")
    _set_types()
