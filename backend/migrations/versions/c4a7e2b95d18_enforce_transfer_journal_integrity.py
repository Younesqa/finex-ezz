"""Allow transfer payouts and enforce journal integrity for transfers

uq_journal_entries_transaction allowed a single journal entry per transaction,
so a collected transfer could never be paid out. It now excludes only the
transaction's own payout entry, which journal_entries_entry_number_key already
keeps unique. The remaining objects reject entries and cash movements that do
not belong to an approved operation.

Revision ID: c4a7e2b95d18
Revises: b81e5d3f7a92
Create Date: 2026-12-21
"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = "c4a7e2b95d18"
down_revision: Union[str, Sequence[str], None] = "b81e5d3f7a92"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")

    # One payout entry plus one other entry per transaction.
    op.execute("""
        CREATE UNIQUE INDEX uq_journal_entries_transaction_new
            ON public.journal_entries (transaction_id)
            WHERE transaction_id IS NOT NULL
              AND entry_number <> 'FINEX-TRANSFER-PAYOUT-' || transaction_id::text
    """)
    op.execute("DROP INDEX public.uq_journal_entries_transaction")
    op.execute("""
        ALTER INDEX public.uq_journal_entries_transaction_new
            RENAME TO uq_journal_entries_transaction
    """)

    # The narrower predicate above cannot serve WHERE transaction_id = ?.
    op.execute("""
        CREATE INDEX idx_journal_entries_transaction_id
            ON public.journal_entries (transaction_id)
            WHERE transaction_id IS NOT NULL
    """)

    # One deposit and one withdrawal per transaction.
    op.execute("""
        CREATE UNIQUE INDEX uq_cashbox_transactions_transaction_type
            ON public.cashbox_transactions (transaction_id, transaction_type)
            WHERE transaction_id IS NOT NULL
    """)

    # Linked entries carry the approved number of their own transaction.
    op.execute("""
        ALTER TABLE public.journal_entries
            ADD CONSTRAINT chk_journal_entry_transaction_number CHECK (
                (transaction_id IS NULL
                    AND entry_number NOT LIKE 'FINEX-TX-%'
                    AND entry_number NOT LIKE 'FINEX-TRANSFER-%')
                OR (transaction_id IS NOT NULL AND entry_number IN (
                    'FINEX-TX-' || transaction_id::text,
                    'FINEX-TRANSFER-COLLECT-' || transaction_id::text,
                    'FINEX-TRANSFER-PAYOUT-' || transaction_id::text))
            )
    """)

    # Unlinked entries come from an approved source. NOT VALID: rows written
    # before this revision are kept and must be reviewed before VALIDATE.
    op.execute("""
        ALTER TABLE public.journal_entries
            ADD CONSTRAINT chk_journal_entry_source CHECK (
                transaction_id IS NOT NULL
                OR entry_number ~ '^(CBX-[0-9A-F]{32}|FINEX-CV-[0-9]+)$'
            ) NOT VALID
    """)

    # Entries start as draft. A transfer entry is posted only when its single
    # cash movement and its lines match the transfer. Other entries are left
    # alone: customer vouchers link their movement after posting.
    op.execute("""
        CREATE FUNCTION public.guard_journal_entry() RETURNS trigger
            LANGUAGE plpgsql
            SET search_path TO 'pg_catalog', 'public', 'pg_temp'
        AS $function$
        DECLARE
            v_collect boolean;
            v_type text;
            v_amount numeric;
            v_currency integer;
            v_sending_branch integer;
            v_links integer;
            v_matching integer;
            v_cash numeric;
        BEGIN
            IF TG_OP = 'INSERT' THEN
                IF NEW.entry_status <> 'draft' THEN
                    RAISE EXCEPTION 'Journal entries must be created as draft';
                END IF;
                RETURN NEW;
            END IF;

            IF NEW.entry_status <> 'posted' OR OLD.entry_status = 'posted'
               OR NEW.entry_number NOT LIKE 'FINEX-TRANSFER-%' THEN
                RETURN NEW;
            END IF;

            v_collect := NEW.entry_number LIKE 'FINEX-TRANSFER-COLLECT-%';
            v_type := CASE WHEN v_collect THEN 'deposit' ELSE 'withdrawal' END;

            SELECT t.amount + CASE WHEN v_collect THEN d.fee_amount ELSE 0 END,
                   t.from_currency_id, t.branch_id
            INTO v_amount, v_currency, v_sending_branch
            FROM public.transactions t
            JOIN public.transfer_details d ON d.transaction_id = t.transaction_id
            WHERE t.transaction_id = NEW.transaction_id
              AND t.transaction_type = 'outgoing_transfer';
            IF NOT FOUND THEN
                RAISE EXCEPTION 'Transfer journal requires an outgoing transfer';
            END IF;

            IF v_collect AND NEW.branch_id IS DISTINCT FROM v_sending_branch THEN
                RAISE EXCEPTION 'Transfer must be collected at its sending branch';
            END IF;

            SELECT count(*),
                   count(*) FILTER (WHERE ct.transaction_id = NEW.transaction_id
                                      AND ct.transaction_type = v_type
                                      AND ct.amount = v_amount
                                      AND cb.currency_id = v_currency
                                      AND cb.branch_id = NEW.branch_id)
            INTO v_links, v_matching
            FROM public.cashbox_journal_links l
            JOIN public.cashbox_transactions ct
              ON ct.cashbox_transaction_id = l.cashbox_transaction_id
            JOIN public.cashboxes cb ON cb.cashbox_id = ct.cashbox_id
            WHERE l.journal_entry_id = NEW.entry_id;
            IF v_links <> 1 OR v_matching <> 1 THEN
                RAISE EXCEPTION
                    'Transfer journal requires exactly one matching cashbox movement';
            END IF;

            IF EXISTS (
                SELECT 1 FROM public.journal_entry_lines
                WHERE entry_id = NEW.entry_id
                GROUP BY entry_id
                HAVING sum(debit) <> sum(credit)
                    OR bool_or(currency_id <> v_currency)
            ) THEN
                RAISE EXCEPTION
                    'Transfer journal must balance in the transfer currency';
            END IF;

            SELECT sum(jl.debit - jl.credit) INTO v_cash
            FROM public.journal_entry_lines jl
            JOIN public.accounts a ON a.account_id = jl.account_id
            WHERE jl.entry_id = NEW.entry_id AND a.account_code = '1100';
            IF v_cash IS DISTINCT FROM
               (CASE WHEN v_collect THEN v_amount ELSE -v_amount END) THEN
                RAISE EXCEPTION
                    'Transfer journal cash line does not match the cashbox movement';
            END IF;

            RETURN NEW;
        END;
        $function$
    """)
    op.execute("REVOKE ALL ON FUNCTION public.guard_journal_entry() FROM PUBLIC")
    op.execute("""
        CREATE TRIGGER trg_guard_journal_entry
            BEFORE INSERT OR UPDATE OF entry_status ON public.journal_entries
            FOR EACH ROW EXECUTE FUNCTION public.guard_journal_entry()
    """)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")

    # The original index cannot hold a collection and a payout for one transfer.
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM public.journal_entries
                WHERE transaction_id IS NOT NULL
                GROUP BY transaction_id HAVING count(*) > 1
            ) THEN
                RAISE EXCEPTION
                    'Cannot downgrade c4a7e2b95d18: paid transfers already have two journal entries';
            END IF;
        END $$
    """)
    op.execute("DROP TRIGGER trg_guard_journal_entry ON public.journal_entries")
    op.execute("DROP FUNCTION public.guard_journal_entry()")
    op.execute("""
        ALTER TABLE public.journal_entries
            DROP CONSTRAINT chk_journal_entry_source,
            DROP CONSTRAINT chk_journal_entry_transaction_number
    """)
    op.execute("DROP INDEX public.uq_cashbox_transactions_transaction_type")
    op.execute("DROP INDEX public.idx_journal_entries_transaction_id")
    op.execute("DROP INDEX public.uq_journal_entries_transaction")
    op.execute("""
        CREATE UNIQUE INDEX uq_journal_entries_transaction
            ON public.journal_entries (transaction_id)
            WHERE transaction_id IS NOT NULL
    """)
