"""Valuation rates belong to a branch

Every rate except the USD base (1 USD = 1 USD) belongs to the branch whose manager
registered it. A journal entry is posted only with a rate of its own branch in force
on the entry date. A branch manager adds and cancels rates of the own branch; every
user reads only the own branch. The API account loses direct reads of the rates and
of audit_logs, which holds the rate history of every branch.

Transfers keep the rate frozen at issue, as before: a payout in another branch posts
with that rate, but only if the paying branch has a rate of its own in force.

The functions keep their logic; only the branch is added where a rate is looked up.
No rate is added or changed.

Revision ID: c5e1f8a2d394
Revises: a7d3e9f20c64
Create Date: 2026-12-22
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c5e1f8a2d394"
down_revision: Union[str, Sequence[str], None] = "a7d3e9f20c64"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


IS_MANAGER = "AND role = 'manager' AND can_manage_exchange_rates"
ACTOR_BRANCH = "(SELECT branch_id FROM public.users WHERE user_id = p_actor_id)"

# (function, text before, text after): each text occurs exactly once.
EDITS = [
    ("finex_api_deposit_owner_capital(integer, integer, numeric, uuid, text)",
     "get_accounting_usd_rate(o_currency_id, CURRENT_TIMESTAMP)",
     "get_accounting_usd_rate(o_currency_id, v_branch::integer, CURRENT_TIMESTAMP)"),
    ("finex_create_transfer_mc",
     "get_accounting_usd_rate(p_currency,now())",
     "get_accounting_usd_rate(p_currency,p_branch::integer,now())"),
    ("finex_post_customer_voucher_internal(integer, integer, integer, numeric, text, uuid, text)",
     "get_accounting_usd_rate(v_box.currency_id,CURRENT_TIMESTAMP)",
     "get_accounting_usd_rate(v_box.currency_id,v_box.branch_id::integer,CURRENT_TIMESTAMP)"),
    ("post_exchange_transaction(integer)",
     "v_item.currency_id,\n            CURRENT_TIMESTAMP",
     "v_item.currency_id,\n            v_tx.branch_id::integer,\n            CURRENT_TIMESTAMP"),
    # A backdated entry needs the rate of its own date; rates never start in the past.
    ("require_official_valuation()",
     "get_accounting_usd_rate(currency_id::integer, CURRENT_TIMESTAMP)",
     "get_accounting_usd_rate(currency_id::integer, NEW.branch_id::integer,\n"
     "                least(NEW.entry_date, CURRENT_TIMESTAMP))"),
    ("finex_api_list_cashboxes(integer, boolean)",
     "public.has_accounting_valuation(cur.currency_id)",
     "public.has_accounting_valuation(cur.currency_id, c.branch_id::integer)"),
    # Every branch manager manages the rates of the own branch.
    ("finex_api_add_valuation_rate(integer, integer, numeric, timestamp with time zone, text, text)",
     IS_MANAGER, "AND role = 'manager'"),
    ("finex_api_add_valuation_rate(integer, integer, numeric, timestamp with time zone, text, text)",
     "(currency_id, usd_per_unit, effective_at, approval_source, created_by, notes)\n"
     "            VALUES\n                (p_currency_id,",
     "(branch_id, currency_id, usd_per_unit, effective_at, approval_source, created_by,\n"
     "                 notes)\n            VALUES\n"
     f"                ({ACTOR_BRANCH}, p_currency_id,"),
    ("finex_api_cancel_valuation_rate(integer, bigint)", IS_MANAGER, "AND role = 'manager'"),
    # A rate of another branch is "not found", which tells nothing about it.
    ("finex_api_cancel_valuation_rate(integer, bigint)",
     "WHERE valuation_id = p_valuation_id;",
     f"WHERE valuation_id = p_valuation_id\n              AND branch_id = {ACTOR_BRANCH};"),
]

# (old signature, new signature, text before, text after)
RESIGNED = [
    ("get_accounting_usd_rate(p_currency_id integer, p_at timestamp with time zone",
     "get_accounting_usd_rate(p_currency_id integer, p_branch_id integer,"
     " p_at timestamp with time zone",
     "WHERE currency_id = p_currency_id\n      AND effective_at <= p_at",
     "WHERE currency_id = p_currency_id\n      AND branch_id = p_branch_id\n"
     "      AND effective_at <= p_at"),
    ("has_accounting_valuation(p_currency_id integer)",
     "has_accounting_valuation(p_currency_id integer, p_branch_id integer)",
     "WHERE currency_id = p_currency_id\n",
     "WHERE currency_id = p_currency_id\n                             AND branch_id = p_branch_id\n"),
]
OLD_IDENTITY = {"get_accounting_usd_rate": "integer, timestamp with time zone",
                "has_accounting_valuation": "integer"}
NEW_IDENTITY = {"get_accounting_usd_rate": "integer, integer, timestamp with time zone",
                "has_accounting_valuation": "integer, integer"}

NEW_FUNCTIONS = (
    "finex_api_branch_currencies(integer)",
    "finex_api_list_valuation_rates(integer)",
)


def _definition(function: str) -> str:
    """By name: the function must be the only one of that name."""
    (definition,) = op.get_bind().scalars(sa.text(
        "SELECT pg_get_functiondef(oid) FROM pg_proc"
        " WHERE pronamespace = 'public'::regnamespace AND proname = :name"
    ), {"name": function.split("(")[0]}).all()
    return definition


def _swap(definition: str, old: str, new: str, what: str) -> str:
    if "\r\n" in definition:
        old, new = old.replace("\n", "\r\n"), new.replace("\n", "\r\n")
    if definition.count(old) != 1:
        raise RuntimeError(f"{what} differs from the reviewed version")
    return definition.replace(old, new)


def _run(definition: str) -> None:
    op.get_bind().exec_driver_sql(definition.replace("%", "%%"))


def _edit_functions(reverse: bool) -> None:
    """CREATE OR REPLACE keeps the owner, the grants and SECURITY DEFINER."""
    for function, old, new in (reversed(EDITS) if reverse else EDITS):
        if reverse:
            old, new = new, old
        _run(_swap(_definition(function), old, new, function))


def _resign_functions(reverse: bool) -> None:
    """A new signature is a new function; it gets the old one's privileges."""
    source, target = (NEW_IDENTITY, OLD_IDENTITY) if reverse else (OLD_IDENTITY, NEW_IDENTITY)
    for old_sig, new_sig, old, new in RESIGNED:
        if reverse:
            old_sig, new_sig, old, new = new_sig, old_sig, new, old
        name = old_sig.split("(")[0]
        before = f"{name}({source[name]})"
        definition = _swap(_definition(before), old_sig, new_sig, name)
        _run(_swap(definition, old, new, name))
        after = f"public.{name}({target[name]})"
        op.execute(f"REVOKE ALL ON FUNCTION {after} FROM PUBLIC")
        roles = op.get_bind().scalars(sa.text(
            "SELECT grantee::regrole::text FROM aclexplode("
            f"(SELECT proacl FROM pg_proc WHERE oid = 'public.{before}'::regprocedure)) "
            "WHERE privilege_type = 'EXECUTE' AND grantee <> 0"
        )).all()
        for role in roles:
            # The API account never reads rates without the branch check of a function.
            if role != "finex_app":
                op.execute(f"GRANT EXECUTE ON FUNCTION {after} TO {role}")
        if reverse:
            _for_api_account(f"GRANT EXECUTE ON FUNCTION {after} TO finex_app")
        op.execute(f"DROP FUNCTION public.{before}")


def _for_api_account(statement: str) -> None:
    op.execute(f"""
        DO $do$ BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finex_app') THEN
                {statement};
            END IF;
        END $do$
    """)


def _refuse_if_official_rates_exist(message: str) -> None:
    if op.get_bind().scalar(sa.text("""
        SELECT EXISTS (SELECT 1 FROM public.accounting_valuation_rates
                       WHERE currency_id <> base_currency_id)
    """)):
        raise RuntimeError(message)


def upgrade() -> None:
    _refuse_if_official_rates_exist(
        "Existing rates have no branch; decide which branch each belongs to first"
    )
    op.execute("""
        ALTER TABLE public.accounting_valuation_rates
            ADD COLUMN branch_id integer
                CONSTRAINT fk_valuation_branch REFERENCES public.branches (branch_id),
            ADD CONSTRAINT chk_valuation_branch
                CHECK ((branch_id IS NULL) = (currency_id = base_currency_id))
    """)
    op.execute("DROP INDEX public.uq_accounting_valuation_time")
    op.execute("""
        CREATE UNIQUE INDEX uq_accounting_valuation_time
            ON public.accounting_valuation_rates (branch_id, currency_id, effective_at)
            NULLS NOT DISTINCT
            WHERE cancelled_at IS NULL
    """)

    _resign_functions(reverse=False)
    _edit_functions(reverse=False)
    leftovers = op.get_bind().scalars(sa.text("""
        SELECT proname FROM pg_proc
        WHERE pronamespace = 'public'::regnamespace AND prokind = 'f'
          AND (prosrc ~ 'get_accounting_usd_rate\\([^,()]+,[^,()]*\\)'
               OR prosrc ~ 'has_accounting_valuation\\([^,()]+\\)')
    """)).all()
    if leftovers:
        raise RuntimeError(f"Rate lookups without a branch remain in {leftovers}")

    # The branch of the actor decides what is read; USD is always enabled.
    op.execute("""
        CREATE FUNCTION public.finex_api_branch_currencies(p_actor_id integer)
            RETURNS TABLE (currency_id integer, currency_code text, is_active boolean,
                           enabled boolean)
            LANGUAGE plpgsql STABLE
            SECURITY DEFINER
            SET search_path TO 'pg_catalog', 'public', 'pg_temp'
        AS $function$
        #variable_conflict use_column
        DECLARE
            v_branch integer;
        BEGIN
            SELECT u.branch_id INTO v_branch
            FROM public.users u WHERE u.user_id = p_actor_id AND u.is_active;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'Not authorized to read valuation rates'
                    USING ERRCODE = '42501';
            END IF;
            RETURN QUERY
            SELECT c.currency_id, c.currency_code::text, c.is_active,
                   public.has_accounting_valuation(c.currency_id, v_branch)
            FROM public.currencies c
            WHERE c.currency_code IN ('USD', 'ILS', 'JOD', 'EUR')
            ORDER BY c.exchange_priority;
        END;
        $function$
    """)
    # A manager gets the history of the own branch, an employee the rates in force.
    op.execute("""
        CREATE FUNCTION public.finex_api_list_valuation_rates(p_actor_id integer)
            RETURNS TABLE (
                valuation_id bigint, currency_id integer, currency_code text,
                base_currency_code text, branch_id integer, usd_per_unit numeric,
                effective_at timestamptz, approval_source text, notes text,
                created_at timestamptz, cancelled_at timestamptz, created_by_name text,
                cancelled_by_name text, status text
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
            IF NOT FOUND THEN
                RAISE EXCEPTION 'Not authorized to read valuation rates'
                    USING ERRCODE = '42501';
            END IF;
            RETURN QUERY
            SELECT * FROM (
                SELECT r.valuation_id, r.currency_id, c.currency_code::text,
                       base.currency_code::text, r.branch_id, r.usd_per_unit,
                       r.effective_at, r.approval_source, r.notes, r.created_at,
                       r.cancelled_at, author.full_name::text, canceller.full_name::text,
                       CASE WHEN r.cancelled_at IS NOT NULL THEN 'cancelled'
                            WHEN r.effective_at > CURRENT_TIMESTAMP THEN 'scheduled'
                            WHEN r.effective_at = max(r.effective_at)
                                 FILTER (WHERE r.cancelled_at IS NULL
                                           AND r.effective_at <= CURRENT_TIMESTAMP)
                                 OVER (PARTITION BY r.currency_id) THEN 'current'
                            ELSE 'superseded' END AS status
                FROM public.accounting_valuation_rates r
                JOIN public.currencies c ON c.currency_id = r.currency_id
                JOIN public.currencies base ON base.currency_id = r.base_currency_id
                LEFT JOIN public.users author ON author.user_id = r.created_by
                LEFT JOIN public.users canceller ON canceller.user_id = r.cancelled_by
                WHERE r.branch_id = v_actor.branch_id
            ) rates
            WHERE v_actor.role = 'manager' OR rates.status = 'current'
            ORDER BY rates.effective_at DESC, rates.valuation_id DESC
            LIMIT 200;
        END;
        $function$
    """)
    for function in NEW_FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION public.{function} FROM PUBLIC")
        _for_api_account(f"GRANT EXECUTE ON FUNCTION public.{function} TO finex_app")
    _for_api_account(
        "REVOKE SELECT ON public.accounting_valuation_rates, public.audit_logs FROM finex_app"
    )


def downgrade() -> None:
    _refuse_if_official_rates_exist("Branch valuation rates would become company-wide")

    _for_api_account(
        "GRANT SELECT ON public.accounting_valuation_rates, public.audit_logs TO finex_app"
    )
    for function in reversed(NEW_FUNCTIONS):
        op.execute(f"DROP FUNCTION public.{function}")
    _edit_functions(reverse=True)
    _resign_functions(reverse=True)
    op.execute("DROP INDEX public.uq_accounting_valuation_time")
    op.execute("""
        CREATE UNIQUE INDEX uq_accounting_valuation_time
            ON public.accounting_valuation_rates (currency_id, effective_at)
            WHERE cancelled_at IS NULL
    """)
    op.execute("""
        ALTER TABLE public.accounting_valuation_rates
            DROP CONSTRAINT chk_valuation_branch,
            DROP COLUMN branch_id
    """)
