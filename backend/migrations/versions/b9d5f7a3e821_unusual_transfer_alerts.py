"""The employee and the managers are told about a transfer that is unusually large

Who sends the same person about the same amount again and again, and then a multiple of it,
may be a victim of fraud or hide where money comes from. Right after such a transfer is
issued, before its money is collected, the employee who issued it and the managers of the
branch get a notification (type unusual_transfer). It stops nothing: they decide.

Compared is only with the same customer and the same beneficiary, over the last year. Two
entries are one beneficiary if they have the same document number or the same name. Unusual
is at least 500 USD and at least 3 times

- the usual transfer: the median of at least 3 earlier ones, or
- the usual month: the median of at least 3 earlier periods of 30 days with transfers. This
  finds an amount that was split. Only the transfer that crosses the limit is announced.

Earlier transfers count once their money was collected, in the official value in USD of their
day. The median is not moved by a single large transfer, but a new habit becomes usual.

The message names amounts, but no person. action_type transfer_alert leads to the transfer.
Whatever goes wrong here is only logged: it never stops a transfer.

Downgrade deletes these notifications.

Revision ID: b9d5f7a3e821
Revises: a8c4e6d2f719
Create Date: 2027-01-02
"""
import importlib.util
from pathlib import Path
from typing import Sequence, Union

from alembic import op


revision: str = "b9d5f7a3e821"
down_revision: Union[str, Sequence[str], None] = "a8c4e6d2f719"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


NEW_TYPE = "unusual_transfer"
FACTOR = 3
EARLIER = 3
LEAST_USD = 500

DETECT = f"""
    CREATE FUNCTION finex_private.detect_unusual_transfer() RETURNS trigger
    LANGUAGE plpgsql SECURITY DEFINER
    SET search_path = pg_catalog, pg_temp SET lock_timeout = '2s'
    AS $function$
    DECLARE
        v_usd numeric;
        v_amount text;
        v_count integer;
        v_usual numeric;
        v_months integer;
        v_usual_month numeric;
        v_month numeric;
        v_message text;
    BEGIN
        SELECT t.amount_usd,
               to_char(t.amount, 'FM999,999,999,999,999,990.00') || ' ' || c.currency_code
               || CASE WHEN c.currency_code = 'USD' THEN ''
                       ELSE ' (ما يعادل ' || to_char(t.amount_usd, 'FM999,999,999,999,999,990.00')
                            || ' USD)' END
        INTO v_usd, v_amount
        FROM public.transactions t
        JOIN public.currencies c ON c.currency_id = t.from_currency_id
        WHERE t.transaction_id = NEW.transaction_id
          AND t.transaction_status NOT IN ('rejected', 'cancelled');
        IF v_usd IS NULL THEN
            RETURN NULL;
        END IF;

        WITH earlier AS (
            SELECT t.amount_usd AS usd, t.transaction_status IN ('approved', 'completed') AS paid,
                   floor(extract(epoch FROM NEW.created_at - t.created_at) / (30 * 86400))
                       AS month
            FROM public.transactions t
            JOIN public.beneficiaries b ON b.beneficiary_id = t.beneficiary_id
            JOIN public.beneficiaries n ON n.beneficiary_id = NEW.beneficiary_id
            WHERE t.customer_id = NEW.customer_id
              AND t.transaction_type = 'outgoing_transfer'
              AND t.transaction_status NOT IN ('rejected', 'cancelled')
              AND t.transaction_id < NEW.transaction_id
              AND t.created_at > NEW.created_at - interval '365 days'
              AND (b.beneficiary_id = n.beneficiary_id
                   OR b.document_type = n.document_type AND b.document_number = n.document_number
                   OR finex_private.work_key(b.full_name_ar)
                      = finex_private.work_key(n.full_name_ar))
        ), months AS (
            SELECT sum(usd) AS usd FROM earlier WHERE paid AND month >= 1 GROUP BY month
        )
        SELECT (SELECT count(*) FROM earlier WHERE paid),
               (SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY usd) FROM earlier WHERE paid),
               (SELECT count(*) FROM months),
               (SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY usd) FROM months),
               (SELECT coalesce(sum(usd), 0) FROM earlier WHERE month < 1)
        INTO v_count, v_usual, v_months, v_usual_month, v_month;

        IF v_count >= {EARLIER} AND v_usd >= {LEAST_USD} AND v_usd >= {FACTOR} * v_usual THEN
            v_message := format(
                'حوالة بمبلغ %s، والمعتاد من هذا المرسل إلى المستفيد نفسه نحو %s USD. '
                'تحقق من سببها قبل إتمامها.',
                v_amount, to_char(v_usual, 'FM999,999,999,999,999,990.00'));
        ELSIF v_months >= {EARLIER} AND v_month + v_usd >= {LEAST_USD}
              AND v_month + v_usd >= {FACTOR} * v_usual_month
              AND v_month < {FACTOR} * v_usual_month THEN
            v_message := format(
                'بلغت حوالات مرسل إلى المستفيد نفسه %s USD خلال 30 يوماً، والمعتاد نحو %s USD. '
                'تحقق من سببها قبل إتمام الأخيرة.',
                to_char(v_month + v_usd, 'FM999,999,999,999,999,990.00'),
                to_char(v_usual_month, 'FM999,999,999,999,999,990.00'));
        ELSE
            RETURN NULL;
        END IF;

        INSERT INTO public.notifications
            (user_id, branch_id, for_managers, notification_type, event_key, title, message,
             action_type, action_id, created_at)
        SELECT u.user_id, u.branch_id, u.user_id <> NEW.user_id, '{NEW_TYPE}',
               'unusual_transfer:' || NEW.transaction_id, 'حركة غير اعتيادية', v_message,
               'transfer_alert', NEW.transaction_id, clock_timestamp()
        FROM public.users u
        WHERE u.is_active AND u.branch_id = NEW.branch_id
          AND (u.user_id = NEW.user_id OR u.role = 'manager')
        ORDER BY u.user_id
        ON CONFLICT (user_id, event_key) DO NOTHING;
        RETURN NULL;
    EXCEPTION WHEN OTHERS THEN
        -- The transfer matters, this hint does not.
        RAISE WARNING 'detection of unusual transfers failed: %', SQLSTATE;
        RETURN NULL;
    END;
    $function$
"""


def _earlier(name: str):
    path = next(Path(__file__).parent.glob(f"{name}_*.py"))
    spec = importlib.util.spec_from_file_location(f"finex_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _set_types(*added: str) -> None:
    deposits = _earlier("a8c4e6d2f719")
    deposits._set_types(deposits.NEW_TYPE, *added)


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    _set_types(NEW_TYPE)
    op.execute("""
        CREATE INDEX ix_transactions_customer_transfers
        ON public.transactions (customer_id, created_at)
        WHERE transaction_type = 'outgoing_transfer'
    """)
    op.get_bind().exec_driver_sql(DETECT.replace("%", "%%"))
    op.execute("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA finex_private FROM PUBLIC")
    # At the end of the transaction, when the transfer is complete.
    op.execute("""
        CREATE CONSTRAINT TRIGGER trg_detect_unusual_transfer
        AFTER INSERT ON public.transactions DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW WHEN (NEW.transaction_type = 'outgoing_transfer'
                           AND NEW.customer_id IS NOT NULL AND NEW.beneficiary_id IS NOT NULL)
        EXECUTE FUNCTION finex_private.detect_unusual_transfer()
    """)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    op.execute("DROP TRIGGER trg_detect_unusual_transfer ON public.transactions")
    op.execute("DROP FUNCTION finex_private.detect_unusual_transfer()")
    op.execute("DROP INDEX public.ix_transactions_customer_transfers")
    op.execute(f"DELETE FROM public.notifications WHERE notification_type = '{NEW_TYPE}'")
    _set_types()
