"""Official valuation rates, and cashbox reads isolated by branch in the database

Valuation rates: every rate names its base currency (USD), approval source, author
and registration time. A rate applies from now or from a later moment, never
backwards. A rate that is not yet in force can be cancelled; nothing else about a
rate can change. Each addition and cancellation is written to audit_logs. No journal
entry is posted in a currency without a rate in force. No rate is added here.

Cashboxes: the API account no longer reads cashboxes, movements or the journal
directly. It calls functions that check in the database who is asking: an employee
gets the own cashbox, a manager also those of the own branch.

Revision ID: a7d3e9f20c64
Revises: f6c2d8a15b90
Create Date: 2026-12-21
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "a7d3e9f20c64"
down_revision: Union[str, Sequence[str], None] = "f6c2d8a15b90"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


RATE_LOOKUP = "AND effective_at <= p_at"
RATE_LOOKUP_ACTIVE = RATE_LOOKUP + "\n      AND cancelled_at IS NULL"

# Not readable by the API account any more; the functions below replace the access.
PRIVATE_TABLES = """
    public.cashboxes, public.cashbox_transactions, public.cashbox_journal_links,
    public.journal_entries, public.journal_entry_lines, public.expenses,
    public.v_cashbox_accounting_audit
"""
API_FUNCTIONS = (
    "has_accounting_valuation(integer)",
    "finex_api_add_valuation_rate(integer, integer, numeric, timestamptz, text, text)",
    "finex_api_cancel_valuation_rate(integer, bigint)",
    "finex_api_list_cashboxes(integer, boolean)",
    "finex_api_cashbox_statement(integer, integer, text, timestamptz, timestamptz, integer, integer)",
    "finex_api_branch_has_cash(integer)",
)


def _replace_in_rate_lookup(old: str, new: str) -> None:
    connection = op.get_bind()
    definition = connection.scalar(sa.text(
        "SELECT pg_get_functiondef("
        "'public.get_accounting_usd_rate(integer, timestamptz)'::regprocedure)"
    )).replace("\r\n", "\n")
    if definition.count(old) != 1:
        raise RuntimeError("get_accounting_usd_rate differs from the reviewed version")
    connection.exec_driver_sql(definition.replace(old, new).replace("%", "%%"))


def _for_api_account(statement: str) -> None:
    """The role does not exist in every database, e.g. a new development one."""
    op.execute(f"""
        DO $do$ BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finex_app') THEN
                {statement};
            END IF;
        END $do$
    """)


def _refuse_if_official_rates_exist(message: str) -> None:
    if op.get_bind().scalar(sa.text("""
        SELECT EXISTS (SELECT 1 FROM public.accounting_valuation_rates r
                       JOIN public.currencies c USING (currency_id)
                       WHERE c.currency_code <> 'USD')
    """)):
        raise RuntimeError(message)


def upgrade() -> None:
    # ---- Valuation rates -----------------------------------------------------
    _refuse_if_official_rates_exist(
        "Existing rates have no recorded approval source; decide on them first"
    )
    usd = op.get_bind().scalar(sa.text(
        "SELECT currency_id FROM public.currencies WHERE currency_code = 'USD'"
    ))
    # The defaults fill the one existing row, USD = 1, which cannot be updated.
    op.execute(f"""
        ALTER TABLE public.accounting_valuation_rates
            ADD COLUMN base_currency_id integer NOT NULL DEFAULT {int(usd)}
                CONSTRAINT fk_valuation_base_currency
                REFERENCES public.currencies (currency_id),
            ADD COLUMN approval_source text NOT NULL DEFAULT 'Accounting base currency',
            ADD COLUMN cancelled_at timestamptz,
            ADD COLUMN cancelled_by integer
                CONSTRAINT fk_valuation_cancelled_by REFERENCES public.users (user_id),
            ADD CONSTRAINT chk_valuation_cancelled
                CHECK ((cancelled_at IS NULL) = (cancelled_by IS NULL))
    """)
    op.execute("""
        ALTER TABLE public.accounting_valuation_rates
            ALTER COLUMN approval_source DROP DEFAULT,
            DROP CONSTRAINT uq_accounting_valuation_time
    """)
    op.execute("""
        CREATE UNIQUE INDEX uq_accounting_valuation_time
            ON public.accounting_valuation_rates (currency_id, effective_at)
            WHERE cancelled_at IS NULL
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION public.validate_accounting_valuation() RETURNS trigger
            LANGUAGE plpgsql
            SET search_path TO 'pg_catalog', 'public', 'pg_temp'
        AS $function$
        DECLARE
            v_currency_code text;
            v_base_code text;
        BEGIN
            SELECT currency_code INTO v_currency_code
            FROM public.currencies WHERE currency_id = NEW.currency_id;
            SELECT currency_code INTO v_base_code
            FROM public.currencies WHERE currency_id = NEW.base_currency_id;
            IF v_currency_code IS NULL THEN
                RAISE EXCEPTION 'Currency not found' USING ERRCODE = 'FX400';
            END IF;
            IF v_base_code IS DISTINCT FROM 'USD' THEN
                RAISE EXCEPTION 'The accounting base currency is USD' USING ERRCODE = 'FX400';
            END IF;
            -- Journal lines keep 8 decimals; more would be lost there.
            IF NEW.usd_per_unit IS NULL OR NEW.usd_per_unit <= 0
               OR NEW.usd_per_unit <> round(NEW.usd_per_unit, 8) THEN
                RAISE EXCEPTION 'Invalid accounting valuation rate' USING ERRCODE = 'FX400';
            END IF;
            IF v_currency_code = 'USD' AND NEW.usd_per_unit <> 1 THEN
                RAISE EXCEPTION 'USD accounting valuation must equal 1' USING ERRCODE = 'FX400';
            END IF;
            IF NEW.effective_at < CURRENT_TIMESTAMP THEN
                RAISE EXCEPTION 'Valuation rates cannot start in the past'
                    USING ERRCODE = 'FX400';
            END IF;
            IF NEW.approval_source IS NULL OR length(btrim(NEW.approval_source)) < 3 THEN
                RAISE EXCEPTION 'Approval source is required' USING ERRCODE = 'FX400';
            END IF;
            IF NEW.created_by IS NULL OR NEW.cancelled_at IS NOT NULL THEN
                RAISE EXCEPTION 'Invalid valuation rate record' USING ERRCODE = 'FX400';
            END IF;
            NEW.created_at := CURRENT_TIMESTAMP;
            RETURN NEW;
        END;
        $function$
    """)
    op.execute("""
        CREATE OR REPLACE FUNCTION public.protect_accounting_valuation() RETURNS trigger
            LANGUAGE plpgsql
            SET search_path TO 'pg_catalog', 'public', 'pg_temp'
        AS $function$
        BEGIN
            -- Only a cancellation, and only while no operation can have used the rate.
            IF TG_OP = 'UPDATE'
               AND to_jsonb(NEW) - 'cancelled_at' - 'cancelled_by'
                   = to_jsonb(OLD) - 'cancelled_at' - 'cancelled_by'
               AND OLD.cancelled_at IS NULL AND NEW.cancelled_at IS NOT NULL
               AND OLD.effective_at > clock_timestamp() + interval '1 minute' THEN
                RETURN NEW;
            END IF;
            RAISE EXCEPTION 'Historical accounting valuation rates cannot be updated or deleted'
                USING ERRCODE = 'FX409';
        END;
        $function$
    """)
    _replace_in_rate_lookup(RATE_LOOKUP, RATE_LOOKUP_ACTIVE)

    op.execute("""
        CREATE FUNCTION public.audit_accounting_valuation() RETURNS trigger
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path TO 'pg_catalog', 'public', 'pg_temp'
        AS $function$
        BEGIN
            INSERT INTO public.audit_logs
                (user_id, action, entity_type, entity_id, old_values, new_values)
            VALUES (
                CASE WHEN TG_OP = 'INSERT' THEN NEW.created_by ELSE NEW.cancelled_by END,
                CASE WHEN TG_OP = 'INSERT' THEN 'valuation_rate_added'
                     ELSE 'valuation_rate_cancelled' END,
                'accounting_valuation_rate', NEW.valuation_id,
                CASE WHEN TG_OP = 'UPDATE' THEN to_jsonb(OLD) END, to_jsonb(NEW)
            );
            RETURN NULL;
        END;
        $function$
    """)
    op.execute("""
        CREATE TRIGGER trg_audit_accounting_valuation
            AFTER INSERT OR UPDATE ON public.accounting_valuation_rates
            FOR EACH ROW EXECUTE FUNCTION public.audit_accounting_valuation()
    """)

    op.execute("""
        CREATE FUNCTION public.has_accounting_valuation(p_currency_id integer)
            RETURNS boolean
            LANGUAGE sql STABLE
            SET search_path TO 'pg_catalog', 'public', 'pg_temp'
        AS $function$
            SELECT EXISTS (SELECT 1 FROM public.currencies
                           WHERE currency_id = p_currency_id AND currency_code = 'USD')
                OR EXISTS (SELECT 1 FROM public.accounting_valuation_rates
                           WHERE currency_id = p_currency_id
                             AND effective_at <= CURRENT_TIMESTAMP
                             AND cancelled_at IS NULL)
        $function$
    """)
    op.execute("""
        CREATE FUNCTION public.require_official_valuation() RETURNS trigger
            LANGUAGE plpgsql
            SET search_path TO 'pg_catalog', 'public', 'pg_temp'
        AS $function$
        BEGIN
            -- Raises when a currency of this entry has no rate in force.
            PERFORM public.get_accounting_usd_rate(currency_id::integer, CURRENT_TIMESTAMP)
            FROM public.journal_entry_lines WHERE entry_id = NEW.entry_id;
            RETURN NEW;
        END;
        $function$
    """)
    op.execute("""
        CREATE TRIGGER trg_require_official_valuation
            BEFORE UPDATE OF entry_status ON public.journal_entries
            FOR EACH ROW
            WHEN (NEW.entry_status = 'posted' AND OLD.entry_status <> 'posted')
            EXECUTE FUNCTION public.require_official_valuation()
    """)

    op.execute("""
        CREATE FUNCTION public.finex_api_add_valuation_rate(
            p_actor_id integer, p_currency_id integer, p_usd_per_unit numeric,
            p_effective_at timestamptz, p_approval_source text, p_notes text
        ) RETURNS bigint
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path TO 'pg_catalog', 'public', 'pg_temp'
        AS $function$
        DECLARE
            v_id bigint;
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM public.users
                           WHERE user_id = p_actor_id AND is_active
                             AND role = 'manager' AND can_manage_exchange_rates) THEN
                RAISE EXCEPTION 'Not authorized to manage valuation rates'
                    USING ERRCODE = '42501';
            END IF;
            IF NOT EXISTS (SELECT 1 FROM public.currencies
                           WHERE currency_id = p_currency_id
                             AND currency_code IN ('ILS', 'JOD', 'EUR')) THEN
                RAISE EXCEPTION 'Rates are kept for ILS, JOD and EUR only'
                    USING ERRCODE = 'FX400';
            END IF;
            INSERT INTO public.accounting_valuation_rates
                (currency_id, usd_per_unit, effective_at, approval_source, created_by, notes)
            VALUES
                (p_currency_id, p_usd_per_unit, coalesce(p_effective_at, CURRENT_TIMESTAMP),
                 btrim(p_approval_source), p_actor_id, nullif(btrim(p_notes), ''))
            RETURNING valuation_id INTO v_id;
            RETURN v_id;
        END;
        $function$
    """)
    op.execute("""
        CREATE FUNCTION public.finex_api_cancel_valuation_rate(
            p_actor_id integer, p_valuation_id bigint
        ) RETURNS void
            LANGUAGE plpgsql
            SECURITY DEFINER
            SET search_path TO 'pg_catalog', 'public', 'pg_temp'
        AS $function$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM public.users
                           WHERE user_id = p_actor_id AND is_active
                             AND role = 'manager' AND can_manage_exchange_rates) THEN
                RAISE EXCEPTION 'Not authorized to manage valuation rates'
                    USING ERRCODE = '42501';
            END IF;
            UPDATE public.accounting_valuation_rates
            SET cancelled_at = clock_timestamp(), cancelled_by = p_actor_id
            WHERE valuation_id = p_valuation_id;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'Valuation rate not found' USING ERRCODE = 'FX404';
            END IF;
        END;
        $function$
    """)

    # ---- Cashbox reads -------------------------------------------------------
    op.execute("""
        CREATE FUNCTION public.finex_api_list_cashboxes(p_actor_id integer, p_branch boolean)
            RETURNS TABLE (
                user_id integer, full_name text, is_active boolean, branch_id integer,
                branch_name text, cashbox_id integer, balance numeric, currency_id integer,
                currency_code text, currency_name text, currency_symbol text,
                accounting_enabled boolean
            )
            LANGUAGE plpgsql STABLE
            SECURITY DEFINER
            SET search_path TO 'pg_catalog', 'public', 'pg_temp'
        AS $function$
        #variable_conflict use_column
        DECLARE
            v_actor record;
        BEGIN
            SELECT u.branch_id, u.role INTO v_actor
            FROM public.users u WHERE u.user_id = p_actor_id AND u.is_active;
            IF NOT FOUND OR (p_branch AND v_actor.role <> 'manager') THEN
                RAISE EXCEPTION 'Not authorized to read these cashboxes'
                    USING ERRCODE = '42501';
            END IF;
            RETURN QUERY
            SELECT u.user_id, u.full_name::text, u.is_active, b.branch_id,
                   b.branch_name::text, c.cashbox_id, c.balance, cur.currency_id,
                   cur.currency_code::text, cur.currency_name::text,
                   cur.currency_symbol::text,
                   public.has_accounting_valuation(cur.currency_id)
            FROM public.cashboxes c
            JOIN public.users u ON u.user_id = c.user_id
            JOIN public.branches b ON b.branch_id = c.branch_id
            JOIN public.currencies cur ON cur.currency_id = c.currency_id
            WHERE c.is_active
              AND CASE WHEN p_branch THEN c.branch_id = v_actor.branch_id
                       ELSE c.user_id = p_actor_id END
            ORDER BY u.full_name, u.user_id, cur.exchange_priority, cur.currency_id;
        END;
        $function$
    """)
    # Totals are counted back from the current balance, so they always agree with it.
    # They come from the same statement as the movements: both see one moment.
    op.execute("""
        CREATE FUNCTION public.finex_api_cashbox_statement(
            p_actor_id integer, p_user_id integer, p_currency_code text,
            p_from timestamptz, p_to timestamptz, p_skip integer, p_limit integer
        ) RETURNS TABLE (currencies json, movements json)
            LANGUAGE plpgsql STABLE
            SECURITY DEFINER
            SET search_path TO 'pg_catalog', 'public', 'pg_temp'
        AS $function$
        #variable_conflict use_column
        DECLARE
            v_actor record;
            v_branch integer;  -- NULL: every branch of the employee's own history
        BEGIN
            SELECT u.branch_id, u.role INTO v_actor
            FROM public.users u WHERE u.user_id = p_actor_id AND u.is_active;
            IF NOT FOUND OR p_user_id IS NULL
               OR (p_user_id <> p_actor_id AND v_actor.role <> 'manager') THEN
                RAISE EXCEPTION 'Not authorized to read this cashbox'
                    USING ERRCODE = '42501';
            END IF;
            IF p_user_id <> p_actor_id THEN
                v_branch := v_actor.branch_id;
            END IF;

            RETURN QUERY
            WITH boxes AS (
                SELECT c.cashbox_id, c.balance, c.branch_id, u.full_name,
                       cur.currency_code, cur.exchange_priority
                FROM public.cashboxes c
                JOIN public.users u ON u.user_id = c.user_id
                JOIN public.currencies cur ON cur.currency_id = c.currency_id
                WHERE c.user_id = p_user_id
                  AND (v_branch IS NULL OR c.branch_id = v_branch)
                  AND (p_currency_code IS NULL OR cur.currency_code = p_currency_code)
            ),
            moves AS (
                SELECT t.*, (p_to IS NULL OR t.created_at < p_to) AS in_period,
                       CASE WHEN t.transaction_type = 'deposit'
                            THEN t.amount ELSE -t.amount END AS delta
                FROM public.cashbox_transactions t
                JOIN boxes USING (cashbox_id)
                WHERE p_from IS NULL OR t.created_at >= p_from
            ),
            per_box AS (
                SELECT cashbox_id,
                       sum(delta) AS since_start,
                       sum(delta) FILTER (WHERE NOT in_period) AS after_end,
                       sum(delta) FILTER (WHERE in_period AND delta > 0) AS total_in,
                       -sum(delta) FILTER (WHERE in_period AND delta < 0) AS total_out,
                       count(*) FILTER (WHERE in_period) AS movement_count
                FROM moves GROUP BY cashbox_id
            ),
            totals AS (
                SELECT min(b.full_name) AS full_name, b.currency_code,
                       min(b.exchange_priority) AS exchange_priority,
                       sum(b.balance - coalesce(p.since_start, 0))::text AS opening_balance,
                       sum(coalesce(p.total_in, 0.00))::text AS total_in,
                       sum(coalesce(p.total_out, 0.00))::text AS total_out,
                       sum(b.balance - coalesce(p.after_end, 0))::text AS closing_balance,
                       sum(coalesce(p.movement_count, 0)) AS movement_count
                FROM boxes b LEFT JOIN per_box p USING (cashbox_id)
                GROUP BY b.currency_code
            ),
            page AS (
                SELECT m.cashbox_transaction_id, b.currency_code, br.branch_name,
                       m.transaction_type, m.amount::text, m.balance_before::text,
                       m.balance_after::text, m.notes, m.created_at,
                       actor.full_name AS performed_by, tx.transfer_reference,
                       je.entry_number AS journal_entry_number
                FROM moves m
                JOIN boxes b USING (cashbox_id)
                JOIN public.branches br ON br.branch_id = b.branch_id
                JOIN public.users actor ON actor.user_id = m.user_id
                LEFT JOIN public.transactions tx ON tx.transaction_id = m.transaction_id
                LEFT JOIN public.cashbox_journal_links l
                       ON l.cashbox_transaction_id = m.cashbox_transaction_id
                LEFT JOIN public.journal_entries je ON je.entry_id = l.journal_entry_id
                WHERE m.in_period
                ORDER BY m.cashbox_transaction_id DESC
                OFFSET p_skip LIMIT p_limit
            )
            SELECT (SELECT json_agg(t ORDER BY t.exchange_priority) FROM totals t),
                   (SELECT json_agg(p ORDER BY p.cashbox_transaction_id DESC) FROM page p);
        END;
        $function$
    """)
    op.execute("""
        CREATE FUNCTION public.finex_api_branch_has_cash(p_branch_id integer)
            RETURNS boolean
            LANGUAGE sql STABLE
            SECURITY DEFINER
            SET search_path TO 'pg_catalog', 'public', 'pg_temp'
        AS $function$
            SELECT EXISTS (SELECT 1 FROM public.cashboxes
                           WHERE branch_id = p_branch_id AND balance <> 0)
        $function$
    """)

    # This deferred check runs at COMMIT as the API account, which can no longer read
    # the journal. Its logic is unchanged and its search_path is already fixed.
    op.execute("ALTER FUNCTION public.ensure_cashbox_movement_accounted() SECURITY DEFINER")
    op.execute("REVOKE ALL ON FUNCTION public.audit_accounting_valuation() FROM PUBLIC")
    op.execute("REVOKE ALL ON FUNCTION public.require_official_valuation() FROM PUBLIC")
    for function in API_FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION public.{function} FROM PUBLIC")
        _for_api_account(f"GRANT EXECUTE ON FUNCTION public.{function} TO finex_app")
    _for_api_account(f"REVOKE SELECT ON {PRIVATE_TABLES} FROM finex_app")


def downgrade() -> None:
    _refuse_if_official_rates_exist("Official valuation rates would lose their approval source")

    _for_api_account(f"GRANT SELECT ON {PRIVATE_TABLES} TO finex_app")
    op.execute("ALTER FUNCTION public.ensure_cashbox_movement_accounted() SECURITY INVOKER")
    op.execute("DROP TRIGGER trg_require_official_valuation ON public.journal_entries")
    op.execute("DROP TRIGGER trg_audit_accounting_valuation ON public.accounting_valuation_rates")
    op.execute("DROP FUNCTION public.require_official_valuation()")
    op.execute("DROP FUNCTION public.audit_accounting_valuation()")
    for function in reversed(API_FUNCTIONS):
        op.execute(f"DROP FUNCTION public.{function}")
    _replace_in_rate_lookup(RATE_LOOKUP_ACTIVE, RATE_LOOKUP)

    op.execute("""
        CREATE OR REPLACE FUNCTION public.protect_accounting_valuation() RETURNS trigger
            LANGUAGE plpgsql
            SET search_path TO 'pg_catalog', 'public', 'pg_temp'
        AS $function$
        BEGIN
            RAISE EXCEPTION
                'Historical accounting valuation rates cannot be updated or deleted';
        END;
        $function$
    """)
    op.execute("""
        CREATE OR REPLACE FUNCTION public.validate_accounting_valuation() RETURNS trigger
            LANGUAGE plpgsql
            SET search_path TO 'pg_catalog', 'public', 'pg_temp'
        AS $function$
        DECLARE
            v_currency_code VARCHAR(3);
        BEGIN
            SELECT currency_code INTO v_currency_code
            FROM public.currencies WHERE currency_id = NEW.currency_id;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'Currency not found';
            END IF;
            IF NEW.usd_per_unit IS NULL OR NEW.usd_per_unit <= 0 THEN
                RAISE EXCEPTION 'Invalid accounting valuation rate';
            END IF;
            IF v_currency_code = 'USD' AND NEW.usd_per_unit <> 1 THEN
                RAISE EXCEPTION 'USD accounting valuation must equal 1';
            END IF;
            IF NEW.effective_at > CURRENT_TIMESTAMP THEN
                RAISE EXCEPTION 'Future accounting valuation dates are not allowed';
            END IF;
            RETURN NEW;
        END;
        $function$
    """)
    op.execute("DROP INDEX public.uq_accounting_valuation_time")
    op.execute("""
        ALTER TABLE public.accounting_valuation_rates
            DROP COLUMN base_currency_id,
            DROP COLUMN approval_source,
            DROP COLUMN cancelled_at,
            DROP COLUMN cancelled_by,
            ADD CONSTRAINT uq_accounting_valuation_time UNIQUE (currency_id, effective_at)
    """)
