"""Add finex_api_deposit_owner_capital

Owner capital deposits were written by cashbox_service.py with direct INSERTs, so
the API account needed write access to the journal and to record_cashbox_movement,
which is enough to forge deposits and withdrawals. This function performs the same
steps with its owner's rights; the API account only needs EXECUTE on it.

Errors meant for the client use SQLSTATE FX400, FX404, FX409 or FX500.

Revision ID: e5b9c1f04a37
Revises: c4a7e2b95d18
Create Date: 2026-12-21
"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = "e5b9c1f04a37"
down_revision: Union[str, Sequence[str], None] = "c4a7e2b95d18"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        CREATE FUNCTION public.finex_api_deposit_owner_capital(
            p_actor_id integer,
            p_cashbox_id integer,
            p_amount numeric,
            p_idempotency_key uuid,
            p_notes text DEFAULT NULL,
            OUT o_movement_id integer,
            OUT o_entry_id bigint,
            OUT o_currency_id integer,
            OUT o_already_processed boolean
        )
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path TO 'pg_catalog', 'public', 'pg_temp'
        AS $function$
        DECLARE
            v_branch integer;
            v_existing record;
            v_rate numeric;
            v_usd numeric;
            v_cash bigint;
            v_capital bigint;
        BEGIN
            SELECT branch_id INTO v_branch
            FROM public.users
            WHERE user_id = p_actor_id AND is_active
              AND (role = 'manager' OR can_manage_cashboxes);
            IF NOT FOUND THEN
                RAISE EXCEPTION 'Not authorized to deposit owner capital'
                    USING ERRCODE = '42501';
            END IF;
            IF p_idempotency_key IS NULL THEN
                RAISE EXCEPTION 'Idempotency key is required' USING ERRCODE = 'FX400';
            END IF;
            IF p_amount IS NULL OR p_amount <= 0 OR p_amount <> round(p_amount, 2)
               OR p_amount = 'Infinity' OR p_amount = 'NaN' THEN
                RAISE EXCEPTION 'Invalid amount' USING ERRCODE = 'FX400';
            END IF;

            PERFORM pg_advisory_xact_lock(hashtextextended(p_idempotency_key::text, 0));

            SELECT ct.cashbox_transaction_id, ct.cashbox_id, ct.user_id,
                   ct.transaction_id, ct.transaction_type, ct.amount,
                   cb.currency_id, je.entry_id, je.entry_status
            INTO v_existing
            FROM public.cashbox_transactions ct
            JOIN public.cashboxes cb ON cb.cashbox_id = ct.cashbox_id
            LEFT JOIN public.cashbox_journal_links l
              ON l.cashbox_transaction_id = ct.cashbox_transaction_id
            LEFT JOIN public.journal_entries je ON je.entry_id = l.journal_entry_id
            WHERE ct.idempotency_key = p_idempotency_key;
            IF FOUND THEN
                IF v_existing.cashbox_id <> p_cashbox_id
                   OR v_existing.user_id <> p_actor_id
                   OR v_existing.transaction_id IS NOT NULL
                   OR v_existing.transaction_type <> 'deposit'
                   OR v_existing.amount <> p_amount THEN
                    RAISE EXCEPTION 'Idempotency key reused with different data'
                        USING ERRCODE = 'FX409';
                END IF;
                IF v_existing.entry_id IS NULL OR v_existing.entry_status <> 'posted' THEN
                    RAISE EXCEPTION 'Previous deposit has incomplete accounting records'
                        USING ERRCODE = 'FX409';
                END IF;
                o_movement_id := v_existing.cashbox_transaction_id;
                o_entry_id := v_existing.entry_id;
                o_currency_id := v_existing.currency_id;
                o_already_processed := true;
                RETURN;
            END IF;

            SELECT currency_id INTO o_currency_id
            FROM public.cashboxes
            WHERE cashbox_id = p_cashbox_id AND branch_id = v_branch AND is_active;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'Active cashbox not found' USING ERRCODE = 'FX404';
            END IF;

            v_rate := public.get_accounting_usd_rate(o_currency_id, CURRENT_TIMESTAMP);
            IF v_rate IS NULL OR v_rate <= 0 THEN
                RAISE EXCEPTION 'Invalid accounting valuation rate' USING ERRCODE = 'FX400';
            END IF;
            v_usd := round(p_amount * v_rate, 2);
            IF v_usd <= 0 THEN
                RAISE EXCEPTION 'Amount is too small for USD accounting valuation'
                    USING ERRCODE = 'FX400';
            END IF;

            SELECT account_id INTO v_cash FROM public.accounts
            WHERE account_code = '1100' AND is_active;
            SELECT account_id INTO v_capital FROM public.accounts
            WHERE account_code = '3100' AND is_active;
            IF v_cash IS NULL OR v_capital IS NULL THEN
                RAISE EXCEPTION 'Required accounting accounts are unavailable'
                    USING ERRCODE = 'FX500';
            END IF;

            INSERT INTO public.journal_entries
                (entry_number, branch_id, transaction_id, created_by, description, entry_status)
            VALUES
                ('CBX-' || upper(replace(p_idempotency_key::text, '-', '')), v_branch, NULL,
                 p_actor_id, 'Owner capital deposited into cashbox', 'draft')
            RETURNING entry_id INTO o_entry_id;

            INSERT INTO public.journal_entry_lines
                (entry_id, account_id, currency_id, debit, credit, exchange_rate,
                 description, debit_usd, credit_usd)
            VALUES
                (o_entry_id, v_cash, o_currency_id, p_amount, 0, v_rate,
                 'Cashbox deposit', v_usd, 0),
                (o_entry_id, v_capital, o_currency_id, 0, p_amount, v_rate,
                 'Owner capital', 0, v_usd);

            o_movement_id := public.record_cashbox_movement(
                p_cashbox_id, p_actor_id, 'deposit', p_amount, NULL,
                p_idempotency_key, p_notes
            );
            INSERT INTO public.cashbox_journal_links (cashbox_transaction_id, journal_entry_id)
            VALUES (o_movement_id, o_entry_id);

            UPDATE public.journal_entries SET entry_status = 'posted'
            WHERE entry_id = o_entry_id;
            o_already_processed := false;
        END;
        $function$
    """)
    op.execute("""
        REVOKE ALL ON FUNCTION public.finex_api_deposit_owner_capital(
            integer, integer, numeric, uuid, text) FROM PUBLIC
    """)


def downgrade() -> None:
    op.execute("""
        DROP FUNCTION public.finex_api_deposit_owner_capital(
            integer, integer, numeric, uuid, text)
    """)
