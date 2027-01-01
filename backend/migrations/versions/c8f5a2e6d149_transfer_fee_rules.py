"""The manager of a branch sets the fee of its transfers, fixed or as a percentage

transfer_fee_rules holds one row for every decision of a manager about one currency of the
own branch; the newest counts and the older ones stay as the history. 'fixed' is an amount in
that currency, 'percent' a share of the amount of the transfer, rounded to cents, and
'manual' returns to what was before: the employee enters the fee. So does a currency without
any row, and nothing changes until a manager decides.

finex_api_create_transfer() refuses a fee that differs from the rule of the sending branch,
whoever issues the transfer. finex_api_set_transfer_fee() takes the manager from
finex_verified_actor(). The API account only reads the table. Transfers that exist keep
their fee.

Downgrade drops the rules with their history.

Revision ID: c8f5a2e6d149
Revises: b4e8d1c7f935
Create Date: 2027-01-01
"""
import importlib.util
from pathlib import Path
from typing import Sequence, Union

from alembic import op


revision: str = "c8f5a2e6d149"
down_revision: Union[str, Sequence[str], None] = "b4e8d1c7f935"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


SET_SIGNATURE = "public.finex_api_set_transfer_fee(integer, text, numeric)"

TABLE = """
    CREATE TABLE public.transfer_fee_rules (
        rule_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        branch_id integer NOT NULL REFERENCES public.branches (branch_id),
        currency_id integer NOT NULL REFERENCES public.currencies (currency_id),
        fee_type varchar(10) NOT NULL CHECK (fee_type IN ('fixed', 'percent', 'manual')),
        fee_value numeric(18,2),
        created_by integer NOT NULL REFERENCES public.users (user_id),
        created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        CONSTRAINT chk_transfer_fee_value CHECK (
            CASE fee_type WHEN 'manual' THEN fee_value IS NULL
                          WHEN 'percent' THEN fee_value IS NOT NULL
                                              AND fee_value BETWEEN 0 AND 100
                          ELSE fee_value IS NOT NULL AND fee_value >= 0
                               AND fee_value < 1e15 END)
    )
"""

REQUIRE = """
    CREATE FUNCTION finex_private.require_transfer_fee(
        p_branch_id integer, p_currency_id integer, p_amount numeric, p_fee numeric
    ) RETURNS void
    LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp
    AS $function$
    DECLARE
        r public.transfer_fee_rules;
    BEGIN
        SELECT * INTO r FROM public.transfer_fee_rules
        WHERE branch_id = p_branch_id AND currency_id = p_currency_id
        ORDER BY rule_id DESC LIMIT 1;
        IF r.fee_type = 'fixed' AND p_fee IS DISTINCT FROM r.fee_value
           OR r.fee_type = 'percent'
              AND p_fee IS DISTINCT FROM round(p_amount * r.fee_value / 100, 2) THEN
            RAISE EXCEPTION 'fee_differs' USING ERRCODE = 'FX409';
        END IF;
    END;
    $function$
"""

SET = """
    CREATE FUNCTION public.finex_api_set_transfer_fee(
        p_currency_id integer, p_type text, p_value numeric
    ) RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    DECLARE
        v_actor public.users;
    BEGIN
        SELECT * INTO v_actor FROM public.users
        WHERE user_id = public.finex_verified_actor() FOR SHARE;
        IF NOT FOUND OR NOT v_actor.is_active OR v_actor.must_change_password
           OR v_actor.role <> 'manager' THEN
            RAISE EXCEPTION 'Not authorized to set transfer fees' USING ERRCODE = '42501';
        END IF;
        PERFORM 1 FROM public.currencies
        WHERE currency_id = p_currency_id AND is_active
          AND currency_code IN ('USD', 'ILS', 'JOD', 'EUR');
        -- The check of the table would round the value first.
        IF NOT FOUND OR p_value <> round(p_value, 2)
           OR (CASE p_type WHEN 'manual' THEN p_value IS NULL
                           WHEN 'percent' THEN p_value BETWEEN 0 AND 100
                           WHEN 'fixed' THEN p_value >= 0 AND p_value < 1e15
               END) IS NOT TRUE THEN
            RAISE EXCEPTION 'invalid_fee_rule' USING ERRCODE = 'FX409';
        END IF;
        INSERT INTO public.transfer_fee_rules
            (branch_id, currency_id, fee_type, fee_value, created_by)
        VALUES (v_actor.branch_id, p_currency_id, p_type, p_value, v_actor.user_id);
    END;
    $function$
"""

EDIT = (
    "finex_api_create_transfer",
    "  RETURN finex_private.request_transfer_approval(",
    "  PERFORM finex_private.require_transfer_fee(p_branch_id,p_currency_id,p_amount,p_fee);\n"
    "  RETURN finex_private.request_transfer_approval(",
)


def _edit_function(reverse: bool) -> None:
    """CREATE OR REPLACE keeps the owner, the grants and SECURITY DEFINER."""
    path = next(Path(__file__).parent.glob("c5e1f8a2d394_*.py"))
    spec = importlib.util.spec_from_file_location("finex_c5e1f8a2d394", path)
    helpers = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helpers)
    function, old, new = EDIT
    if reverse:
        old, new = new, old
    helpers._run(helpers._swap(helpers._definition(function), old, new, function))


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    op.execute(TABLE)
    op.execute("CREATE INDEX ix_transfer_fee_rules_current ON public.transfer_fee_rules"
               " (branch_id, currency_id, rule_id DESC)")
    op.execute(REQUIRE)
    op.execute(SET)
    _edit_function(reverse=False)
    op.execute("REVOKE ALL ON public.transfer_fee_rules FROM PUBLIC")
    op.execute("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA finex_private FROM PUBLIC")
    op.execute(f"REVOKE ALL ON FUNCTION {SET_SIGNATURE} FROM PUBLIC")
    op.execute(f"""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finex_app') THEN
                GRANT SELECT ON public.transfer_fee_rules TO finex_app;
                GRANT EXECUTE ON FUNCTION {SET_SIGNATURE} TO finex_app;
            END IF;
        END $$
    """)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    _edit_function(reverse=True)
    op.execute(f"DROP FUNCTION {SET_SIGNATURE}")
    op.execute("DROP FUNCTION finex_private.require_transfer_fee(integer, integer, numeric,"
               " numeric)")
    op.execute("DROP TABLE public.transfer_fee_rules")
