"""An employee's large transfer waits for a manager of the branch

From transfer_approval_threshold_usd on (5000 USD, or as much in another currency at the
valuation rate that the transfer froze), a transfer that an employee issues gets a row in
approvals, as large exchanges do. Until a manager of the sending branch has approved it,
finex_api_collect_transfer() refuses it, so no money moves; a rejected transfer is closed for
good. finex_api_decide_transfer() takes the manager from finex_verified_actor(). Transfers
that a manager issues need no approval.

The managers of the branch are told of the request, and the employee of the decision. Unlike
the other notifications these name the amount and its currency, which the managers asked for;
still no person and no reference. Push messages keep their one fixed text.

Transfers that were issued before have no row in approvals and are collected as before.

Downgrade is refused while a transfer waits for a decision. It deletes the notifications of
the two new types.

Revision ID: b4e8d1c7f935
Revises: a9c4f7e1d358
Create Date: 2027-01-01
"""
import importlib.util
from pathlib import Path
from typing import Sequence, Union

from alembic import op


revision: str = "b4e8d1c7f935"
down_revision: Union[str, Sequence[str], None] = "a9c4f7e1d358"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


THRESHOLD = "transfer_approval_threshold_usd"
NEW_TYPES = ("transfer_request", "transfer_decision")
DECIDE_SIGNATURE = "public.finex_api_decide_transfer(integer, boolean, text)"

# %s is the amount with its currency.
NEW_TEXTS = """            ('large_transfer_requested', 'طلب حوالة يحتاج موافقتك',
             'هناك طلب حوالة بقيمة %s. افتح طلبات الحوالات للموافقة أو الرفض.'),
            ('large_transfer_approved', 'تمت الموافقة على الحوالة',
             'وافق مدير الفرع على حوالة بقيمة %s. يمكنك تحصيلها الآن.'),
            ('large_transfer_rejected', 'رُفضت الحوالة',
             'رفض مدير الفرع حوالة بقيمة %s. افتح الطلب لمعرفة السبب.'),
"""

REQUEST = f"""
    CREATE FUNCTION finex_private.request_transfer_approval(p_transaction_id integer)
    RETURNS integer
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp
    AS $function$
    DECLARE
        v_from numeric;
    BEGIN
        SELECT setting_value::numeric INTO v_from FROM public.system_settings
        WHERE setting_key = '{THRESHOLD}';
        IF (v_from > 0) IS NOT TRUE THEN
            RAISE EXCEPTION 'approval_not_configured' USING ERRCODE = 'FX409';
        END IF;
        INSERT INTO public.approvals (transaction_id, requested_by)
        SELECT t.transaction_id, t.user_id
        FROM public.transactions t JOIN public.users u ON u.user_id = t.user_id
        WHERE t.transaction_id = p_transaction_id
          AND u.role <> 'manager' AND t.amount_usd >= v_from;
        RETURN p_transaction_id;
    END;
    $function$
"""

REQUIRE = """
    CREATE FUNCTION finex_private.require_transfer_approval(p_transaction_id integer)
    RETURNS void
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp
    AS $function$
    DECLARE
        v_status text;
    BEGIN
        -- Waits for a decision that is being made; the next statement sees it.
        PERFORM 1 FROM public.transactions
        WHERE transaction_id = p_transaction_id FOR UPDATE;
        SELECT approval_status INTO v_status FROM public.approvals
        WHERE transaction_id = p_transaction_id AND approval_status <> 'approved' LIMIT 1;
        IF FOUND THEN
            RAISE EXCEPTION USING MESSAGE = 'transfer_approval_' || v_status, ERRCODE = 'FX409';
        END IF;
    END;
    $function$
"""

DECIDE = """
    CREATE FUNCTION public.finex_api_decide_transfer(
        p_transaction_id integer, p_approve boolean, p_reason text
    ) RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    DECLARE
        v_actor public.users;
        v_reason text := nullif(btrim(p_reason), '');
    BEGIN
        SELECT * INTO v_actor FROM public.users
        WHERE user_id = public.finex_verified_actor() FOR SHARE;
        IF NOT FOUND OR NOT v_actor.is_active OR v_actor.must_change_password
           OR v_actor.role <> 'manager' THEN
            RAISE EXCEPTION 'Not authorized to decide transfers' USING ERRCODE = '42501';
        END IF;
        IF p_approve IS NULL OR length(v_reason) NOT BETWEEN 5 AND 500
           OR NOT p_approve AND v_reason IS NULL THEN
            RAISE EXCEPTION 'reason_required' USING ERRCODE = 'FX409';
        END IF;

        -- Like the collection: the transaction first. Another branch's is "not found".
        PERFORM 1 FROM public.transactions t
        WHERE t.transaction_id = p_transaction_id AND t.branch_id = v_actor.branch_id
          AND t.transaction_type = 'outgoing_transfer'
          AND EXISTS (SELECT 1 FROM public.approvals a
                      WHERE a.transaction_id = t.transaction_id)
        FOR UPDATE;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'request_not_found' USING ERRCODE = 'FX404';
        END IF;
        UPDATE public.approvals
        SET approval_status = CASE WHEN p_approve THEN 'approved' ELSE 'rejected' END,
            reviewed_by = v_actor.user_id, reviewed_at = clock_timestamp(),
            review_notes = v_reason
        WHERE transaction_id = p_transaction_id AND approval_status = 'pending';
        IF NOT FOUND THEN
            RAISE EXCEPTION 'already_decided' USING ERRCODE = 'FX409';
        END IF;
        IF NOT p_approve THEN
            UPDATE public.transactions SET transaction_status = 'rejected'
            WHERE transaction_id = p_transaction_id;
            UPDATE public.transfer_details SET payout_status = 'cancelled'
            WHERE transaction_id = p_transaction_id;
        END IF;
    END;
    $function$
"""

NOTIFY = """
    CREATE FUNCTION finex_private.notify_transfer_approval() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    DECLARE
        v_branch integer;
        v_amount text;
        v_request boolean := NEW.approval_status = 'pending';
    BEGIN
        SELECT t.branch_id,
               to_char(t.amount, 'FM999,999,999,999,999,990.00') || ' ' || c.currency_code
               || CASE WHEN c.currency_code = 'USD' THEN ''
                       ELSE ' (ما يعادل '
                            || to_char(t.amount_usd, 'FM999,999,999,999,999,990.00')
                            || ' USD)' END
        INTO v_branch, v_amount
        FROM public.transactions t
        JOIN public.currencies c ON c.currency_id = t.from_currency_id
        WHERE t.transaction_id = NEW.transaction_id
          AND t.transaction_type = 'outgoing_transfer';
        IF NOT FOUND THEN    -- an exchange
            RETURN NULL;
        END IF;
        INSERT INTO public.notifications
            (user_id, branch_id, for_managers, notification_type, event_key, title, message,
             action_type, action_id, created_at)
        SELECT u.user_id, u.branch_id, v_request,
               CASE WHEN v_request THEN 'transfer_request' ELSE 'transfer_decision' END,
               format('transfer_approval:%s:%s', NEW.transaction_id, NEW.approval_status),
               x.title, format(x.message, v_amount),
               'transfer', NEW.transaction_id, clock_timestamp()
        FROM public.users u,
             finex_private.notification_text('large_transfer_'
                 || CASE WHEN v_request THEN 'requested' ELSE NEW.approval_status END) x
        WHERE u.is_active AND u.branch_id = v_branch
          AND CASE WHEN v_request
                   THEN u.role = 'manager' AND u.user_id <> NEW.requested_by
                   ELSE u.user_id = NEW.requested_by END
        ORDER BY u.user_id
        ON CONFLICT (user_id, event_key) DO NOTHING;
        RETURN NULL;
    END;
    $function$
"""

# (function, text before, text after): each text occurs exactly once.
EDITS = (
    ("finex_api_create_transfer",
     """  RETURN public.finex_create_transfer_mc(
    p_branch_id,p_actor_id,p_customer_id,p_beneficiary_id,
    p_currency_id,p_amount,p_fee,p_qr_hash,p_qr_expiry
  );""",
     """  RETURN finex_private.request_transfer_approval(public.finex_create_transfer_mc(
    p_branch_id,p_actor_id,p_customer_id,p_beneficiary_id,
    p_currency_id,p_amount,p_fee,p_qr_hash,p_qr_expiry
  ));"""),
    ("finex_api_collect_transfer",
     "  RETURN public.finex_collect_transfer_mc(",
     "  PERFORM finex_private.require_transfer_approval(p_transaction_id);\n"
     "  RETURN public.finex_collect_transfer_mc("),
)


def _earlier(name: str):
    """An earlier migration, for its definitions and helpers."""
    path = next(Path(__file__).parent.glob(f"{name}_*.py"))
    spec = importlib.util.spec_from_file_location(f"finex_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _edit_functions(reverse: bool) -> None:
    """CREATE OR REPLACE keeps the owner, the grants and SECURITY DEFINER."""
    helpers = _earlier("c5e1f8a2d394")
    for function, old, new in EDITS:
        if reverse:
            old, new = new, old
        helpers._run(helpers._swap(helpers._definition(function), old, new, function))


def _set_texts(new: bool) -> None:
    before = _earlier("f4b9d2e6a815")
    function = _earlier("c3d9e5a7f148").TEXT.replace(
        "CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
    if function.count(before.FIRST_TEXT) != 1:
        raise RuntimeError("c3d9e5a7f148 has other texts than expected")
    op.execute(function.replace(
        before.FIRST_TEXT,
        before.NEW_TEXT + (NEW_TEXTS if new else "") + before.FIRST_TEXT))


def _set_types(*added: str) -> None:
    before = _earlier("f4b9d2e6a815")
    before._set_types(before.NEW_TYPE, *added)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    op.execute(f"""
        INSERT INTO public.system_settings (setting_key, setting_value, description)
        VALUES ('{THRESHOLD}', '5000',
                'An employee''s transfer from this value in USD on needs a manager')
        ON CONFLICT (setting_key) DO NOTHING
    """)
    op.execute("CREATE INDEX ix_approvals_transaction ON public.approvals (transaction_id)")
    _set_types(*NEW_TYPES)
    _set_texts(new=True)
    for statement in (REQUEST, REQUIRE, DECIDE, NOTIFY):
        op.execute(statement)
    _edit_functions(reverse=False)
    op.execute("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA finex_private FROM PUBLIC")
    op.execute(f"REVOKE ALL ON FUNCTION {DECIDE_SIGNATURE} FROM PUBLIC")
    op.execute(f"""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finex_app') THEN
                GRANT EXECUTE ON FUNCTION {DECIDE_SIGNATURE} TO finex_app;
            END IF;
        END $$
    """)
    op.execute("""
        CREATE TRIGGER trg_notify_transfer_approval
        AFTER INSERT OR UPDATE OF approval_status ON public.approvals FOR EACH ROW
        EXECUTE FUNCTION finex_private.notify_transfer_approval()
    """)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM public.approvals a
                       JOIN public.transactions t USING (transaction_id)
                       WHERE t.transaction_type = 'outgoing_transfer'
                         AND a.approval_status = 'pending') THEN
                RAISE EXCEPTION 'Decide the pending transfers before the downgrade';
            END IF;
        END $$
    """)
    op.execute("DROP TRIGGER trg_notify_transfer_approval ON public.approvals")
    _edit_functions(reverse=True)
    op.execute(f"DROP FUNCTION {DECIDE_SIGNATURE}")
    op.execute("DROP FUNCTION finex_private.notify_transfer_approval()")
    op.execute("DROP FUNCTION finex_private.require_transfer_approval(integer)")
    op.execute("DROP FUNCTION finex_private.request_transfer_approval(integer)")
    op.execute("DELETE FROM public.notifications WHERE notification_type IN ("
               + ", ".join(f"'{name}'" for name in NEW_TYPES) + ")")
    _set_texts(new=False)
    _set_types()
    op.execute("DROP INDEX public.ix_approvals_transaction")
    op.execute(f"DELETE FROM public.system_settings WHERE setting_key = '{THRESHOLD}'")
