"""The approval of a large transfer puts its money into the cashbox of the employee

finex_api_decide_transfer() now collects an approved transfer in the same transaction: the
amount with the fee goes into the cashbox of the employee who asked, in the currency of the
transfer, and the entry is posted, as when the employee collects a smaller transfer. If that
cannot be done, the approval is refused and the request keeps waiting.

Collecting it once more is refused with a message of its own. Transfers that were approved
before keep waiting for the employee to collect them.

Revision ID: e5b3c8d7f261
Revises: d2a7f4c8e159
Create Date: 2027-01-02
"""
import importlib.util
from pathlib import Path
from typing import Sequence, Union

from alembic import op


revision: str = "e5b3c8d7f261"
down_revision: Union[str, Sequence[str], None] = "d2a7f4c8e159"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# (text before, text after): each text occurs exactly once.
DECIDE_EDITS = (
    ("        v_actor public.users;\n",
     "        v_actor public.users;\n"
     "        v_employee public.users;\n"
     "        v_cashbox integer;\n"),
    ("""            UPDATE public.transfer_details SET payout_status = 'cancelled'
            WHERE transaction_id = p_transaction_id;
        END IF;
""",
     """            UPDATE public.transfer_details SET payout_status = 'cancelled'
            WHERE transaction_id = p_transaction_id;
            RETURN;
        END IF;

        -- The money of an approved transfer goes into the cashbox of who issued it.
        SELECT u.* INTO v_employee
        FROM public.transactions t JOIN public.users u ON u.user_id = t.user_id
        WHERE t.transaction_id = p_transaction_id FOR SHARE OF u;
        IF NOT v_employee.is_active OR v_employee.branch_id <> v_actor.branch_id THEN
            RAISE EXCEPTION 'employee_unavailable' USING ERRCODE = 'FX409';
        END IF;
        SELECT b.cashbox_id INTO v_cashbox
        FROM public.cashboxes b JOIN public.transactions t
          ON t.from_currency_id = b.currency_id AND t.branch_id = b.branch_id
        WHERE t.transaction_id = p_transaction_id AND b.user_id = v_employee.user_id
          AND b.is_active;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'employee_without_cashbox' USING ERRCODE = 'FX409';
        END IF;
        PERFORM public.finex_collect_transfer_mc(
            p_transaction_id, v_cashbox, v_employee.user_id);
"""),
)
# An employee whose screen still shows the transfer as waiting.
REQUIRE_EDITS = (
    ("""ERRCODE = 'FX409';
        END IF;
""",
     """ERRCODE = 'FX409';
        END IF;
        IF EXISTS (SELECT 1 FROM public.approvals a JOIN public.transactions t
                     USING (transaction_id)
                   WHERE t.transaction_id = p_transaction_id
                     AND t.transaction_status <> 'pending') THEN
            RAISE EXCEPTION 'transfer_already_collected' USING ERRCODE = 'FX409';
        END IF;
"""),
)
TEXT_EDITS = (
    ("وافق مدير الفرع على حوالة بقيمة %s. يمكنك تحصيلها الآن.",
     "وافق مدير الفرع على حوالة بقيمة %s، وأُضيفت مع عمولتها إلى صندوقك."
     " استلم المبلغ من المرسل."),
)


def _edit(signature: str, edits, reverse: bool) -> None:
    """CREATE OR REPLACE keeps the owner, the grants and SECURITY DEFINER."""
    path = next(Path(__file__).parent.glob("c5e1f8a2d394_*.py"))
    spec = importlib.util.spec_from_file_location("finex_c5e1f8a2d394", path)
    helpers = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helpers)
    definition = op.get_bind().exec_driver_sql(
        f"SELECT pg_get_functiondef('{signature}'::regprocedure)").scalar_one()
    for old, new in edits:
        definition = helpers._swap(
            definition, *((new, old) if reverse else (old, new)), signature)
    helpers._run(definition)


def _edit_all(reverse: bool) -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    _edit("public.finex_api_decide_transfer(integer, boolean, text)", DECIDE_EDITS, reverse)
    _edit("finex_private.require_transfer_approval(integer)", REQUIRE_EDITS, reverse)
    _edit("finex_private.notification_text(text)", TEXT_EDITS, reverse)


def upgrade() -> None:
    _edit_all(reverse=False)


def downgrade() -> None:
    _edit_all(reverse=True)
