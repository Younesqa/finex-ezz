"""Give every employee a cashbox with USD, ILS, JOD and EUR balances

An employee's cashbox is the set of cashboxes rows that carry the employee's
user_id, one row per currency, so existing foreign keys, movements, journal links
and the finex_api_* functions keep working. Rows without user_id are the previous
branch cashboxes; this revision leaves them and their balances unchanged.

A trigger on users creates the four zero balances. They do not depend on exchange
or valuation rates. When an employee changes branch, the old rows are kept inactive
because their history belongs to the old branch's journal; this needs zero balances.

A trigger on cashbox_transactions accepts a movement only on the cashbox of the
employee who performs it. The one exception is a manager's owner-capital deposit.

Revision ID: f6c2d8a15b90
Revises: e5b9c1f04a37
Create Date: 2026-12-21
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "f6c2d8a15b90"
down_revision: Union[str, Sequence[str], None] = "e5b9c1f04a37"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# post_exchange_transaction looked cashboxes up by branch and currency, which now
# matches the cashbox of every employee in the branch.
EXCHANGE_JOIN = "AND cb.branch_id = v_tx.branch_id"
EXCHANGE_JOIN_OWNED = EXCHANGE_JOIN + "\n         AND cb.user_id = v_tx.user_id"


def _replace_in_exchange_function(old: str, new: str) -> None:
    connection = op.get_bind()
    definition = connection.scalar(sa.text(
        "SELECT pg_get_functiondef('public.post_exchange_transaction(integer)'::regprocedure)"
    )).replace("\r\n", "\n")
    if definition.count(old) != 1:
        raise RuntimeError("post_exchange_transaction differs from the reviewed version")
    connection.exec_driver_sql(definition.replace(old, new).replace("%", "%%"))


def upgrade() -> None:
    op.execute("ALTER TABLE public.cashboxes ADD COLUMN user_id integer")
    op.execute("""
        ALTER TABLE public.cashboxes ADD CONSTRAINT fk_cashbox_user
            FOREIGN KEY (user_id) REFERENCES public.users (user_id)
    """)
    op.execute("ALTER TABLE public.cashboxes DROP CONSTRAINT uq_branch_currency")
    op.execute("""
        CREATE UNIQUE INDEX uq_branch_cashbox_currency
            ON public.cashboxes (branch_id, currency_id) WHERE user_id IS NULL
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_employee_cashbox_branch_currency
            ON public.cashboxes (user_id, branch_id, currency_id) WHERE user_id IS NOT NULL
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_employee_active_cashbox_currency
            ON public.cashboxes (user_id, currency_id)
            WHERE user_id IS NOT NULL AND is_active
    """)

    op.execute("""
        CREATE FUNCTION public.ensure_employee_cashbox() RETURNS trigger
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path TO 'pg_catalog', 'public', 'pg_temp'
        AS $function$
        BEGIN
            IF TG_OP = 'UPDATE' AND NEW.branch_id = OLD.branch_id THEN
                RETURN NULL;
            END IF;

            -- Wait for running movements before reading the balances.
            PERFORM 1 FROM public.cashboxes
            WHERE user_id = NEW.user_id ORDER BY cashbox_id FOR UPDATE;
            IF EXISTS (
                SELECT 1 FROM public.cashboxes
                WHERE user_id = NEW.user_id AND branch_id <> NEW.branch_id AND balance <> 0
            ) THEN
                RAISE EXCEPTION 'Employee cashbox must be empty before changing branch'
                    USING ERRCODE = 'FX409';
            END IF;
            UPDATE public.cashboxes SET is_active = false, updated_at = CURRENT_TIMESTAMP
            WHERE user_id = NEW.user_id AND branch_id <> NEW.branch_id AND is_active;

            INSERT INTO public.cashboxes (branch_id, currency_id, user_id)
            SELECT NEW.branch_id, currency_id, NEW.user_id
            FROM public.currencies
            WHERE currency_code IN ('USD', 'ILS', 'JOD', 'EUR')
            ORDER BY currency_id
            ON CONFLICT (user_id, branch_id, currency_id) WHERE user_id IS NOT NULL
            DO UPDATE SET is_active = true, updated_at = CURRENT_TIMESTAMP;
            RETURN NULL;
        END;
        $function$
    """)
    op.execute("""
        CREATE TRIGGER trg_ensure_employee_cashbox
            AFTER INSERT OR UPDATE OF branch_id ON public.users
            FOR EACH ROW EXECUTE FUNCTION public.ensure_employee_cashbox()
    """)

    op.execute("""
        CREATE FUNCTION public.enforce_cashbox_owner() RETURNS trigger
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path TO 'pg_catalog', 'public', 'pg_temp'
        AS $function$
        DECLARE
            v_owner integer;
        BEGIN
            SELECT user_id INTO v_owner
            FROM public.cashboxes WHERE cashbox_id = NEW.cashbox_id;
            IF v_owner = NEW.user_id THEN
                RETURN NEW;
            END IF;

            -- Previous branch cashboxes keep accepting movements without a transaction.
            IF v_owner IS NULL AND NEW.transaction_id IS NULL THEN
                RETURN NEW;
            END IF;

            -- Owner capital that a manager deposits. Customer vouchers also have no
            -- transaction, but their cash belongs in the cashbox of whoever took it.
            IF NEW.transaction_id IS NULL AND NEW.transaction_type = 'deposit'
               AND EXISTS (SELECT 1 FROM public.users
                           WHERE user_id = NEW.user_id AND role = 'manager' AND is_active)
               AND NOT EXISTS (SELECT 1 FROM public.customer_vouchers
                               WHERE idempotency_key = NEW.idempotency_key) THEN
                RETURN NEW;
            END IF;

            RAISE EXCEPTION 'Cashbox does not belong to the employee'
                USING ERRCODE = '42501';
        END;
        $function$
    """)
    op.execute("""
        CREATE TRIGGER trg_enforce_cashbox_owner
            BEFORE INSERT ON public.cashbox_transactions
            FOR EACH ROW EXECUTE FUNCTION public.enforce_cashbox_owner()
    """)
    op.execute("REVOKE ALL ON FUNCTION public.ensure_employee_cashbox() FROM PUBLIC")
    op.execute("REVOKE ALL ON FUNCTION public.enforce_cashbox_owner() FROM PUBLIC")

    _replace_in_exchange_function(EXCHANGE_JOIN, EXCHANGE_JOIN_OWNED)

    op.execute("""
        INSERT INTO public.cashboxes (branch_id, currency_id, user_id)
        SELECT u.branch_id, c.currency_id, u.user_id
        FROM public.users u CROSS JOIN public.currencies c
        WHERE c.currency_code IN ('USD', 'ILS', 'JOD', 'EUR')
        ORDER BY u.user_id, c.currency_id
    """)


def downgrade() -> None:
    # Employee cashboxes that already hold history cannot be removed.
    used = op.get_bind().scalar(sa.text("""
        SELECT EXISTS (
            SELECT 1 FROM public.cashboxes c
            WHERE c.user_id IS NOT NULL AND (c.balance <> 0 OR EXISTS (
                SELECT 1 FROM public.cashbox_transactions t
                WHERE t.cashbox_id = c.cashbox_id)))
    """))
    if used:
        raise RuntimeError("Employee cashboxes already have balances or movements")

    _replace_in_exchange_function(EXCHANGE_JOIN_OWNED, EXCHANGE_JOIN)
    op.execute("DROP TRIGGER trg_enforce_cashbox_owner ON public.cashbox_transactions")
    op.execute("DROP FUNCTION public.enforce_cashbox_owner()")
    op.execute("DROP TRIGGER trg_ensure_employee_cashbox ON public.users")
    op.execute("DROP FUNCTION public.ensure_employee_cashbox()")
    op.execute("DELETE FROM public.cashboxes WHERE user_id IS NOT NULL")
    op.execute("DROP INDEX public.uq_employee_active_cashbox_currency")
    op.execute("DROP INDEX public.uq_employee_cashbox_branch_currency")
    op.execute("DROP INDEX public.uq_branch_cashbox_currency")
    op.execute("""
        ALTER TABLE public.cashboxes
            ADD CONSTRAINT uq_branch_currency UNIQUE (branch_id, currency_id)
    """)
    op.execute("ALTER TABLE public.cashboxes DROP CONSTRAINT fk_cashbox_user")
    op.execute("ALTER TABLE public.cashboxes DROP COLUMN user_id")
