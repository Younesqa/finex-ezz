"""The system settings can be changed from the app

Until now system_settings was only written by migrations. finex_api_set_system_settings()
lets whoever holds can_manage_system_settings (every manager) change the settings listed in
RULES, which apply to all branches. base_currency stays as it is: the books are kept in it.

An optional setting that is cleared is stored as an empty text. Every change is written to
audit_logs with the old and the new values; of the logo only its hash.

transfer_max_usd is new: finex_private.request_transfer_approval(), which every new transfer
passes, refuses a transfer above it, whoever issues it.

Downgrade removes the new settings; changed thresholds keep their values.

Revision ID: a6d1e9c4b782
Revises: f3b6d8a1c470
Create Date: 2027-01-01
"""
from typing import Sequence, Union

from alembic import op


revision: str = "a6d1e9c4b782"
down_revision: Union[str, Sequence[str], None] = "f3b6d8a1c470"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


SIGNATURE = "public.finex_api_set_system_settings(jsonb)"

AMOUNT = r"coalesce(substring(v_value FROM '^[0-9]{1,12}(?:\.[0-9]{1,2})?$')::numeric, 0) > 0"

# v_value is NULL when the setting is cleared; a required one is then not true.
RULES = {
    "company_name_ar": "length(v_value) <= 150",
    "company_name_en": "v_value IS NULL OR length(v_value) <= 150",
    "company_phone": "v_value IS NULL OR v_value ~ '^(05[0-9]{8}|0[2489][0-9]{7})$'",
    "company_address": "v_value IS NULL OR length(v_value) <= 300",
    "company_email": "v_value IS NULL OR length(v_value) <= 254"
                     r" AND v_value ~ '^[^@\s]+@[^@\s]+\.[^@\s]+$'",
    "company_logo": "v_value IS NULL OR length(v_value) <= 410000"
                    " AND v_value ~ '^[A-Za-z0-9+/]+={0,2}$'",
    "receipt_show_logo": "v_value IN ('true', 'false')",
    "receipt_show_address": "v_value IN ('true', 'false')",
    "receipt_footer": "v_value IS NULL OR length(v_value) <= 300",
    "receipt_paper": "v_value IN ('A4', '80mm')",
    "transfer_max_usd": f"v_value IS NULL OR {AMOUNT}",
    "transfer_approval_threshold_usd": AMOUNT,
    "exchange_approval_threshold_usd": AMOUNT,
    "customer_identification_threshold_usd": AMOUNT,
}
KEPT = ("transfer_approval_threshold_usd", "exchange_approval_threshold_usd",
        "customer_identification_threshold_usd")

SET = """
    CREATE FUNCTION public.finex_api_set_system_settings(p_changes jsonb) RETURNS void
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $function$
    DECLARE
        v_actor integer := public.finex_verified_actor();
        v_key text;
        v_value text;
        v_before text;
        v_old jsonb := '{}';
        v_new jsonb := '{}';
    BEGIN
        PERFORM finex_private.require_actor(v_actor, 'can_manage_system_settings');
        IF jsonb_typeof(p_changes) IS DISTINCT FROM 'object' THEN
            RAISE EXCEPTION 'الإعدادات غير صالحة.' USING ERRCODE = 'FX400';
        END IF;
        -- One at a time, so that the log has what each change really replaced.
        PERFORM pg_advisory_xact_lock(hashtext('finex_system_settings'));
        FOR v_key, v_value IN
            SELECT key, nullif(btrim(value), '') FROM jsonb_each_text(p_changes) ORDER BY key
        LOOP
            IF (CASE v_key
%s
                ELSE false END) IS NOT TRUE THEN
                RAISE EXCEPTION 'قيمة الإعداد غير صالحة: %%', left(v_key, 100)
                    USING ERRCODE = 'FX400';
            END IF;
            SELECT nullif(setting_value, '') INTO v_before
            FROM public.system_settings WHERE setting_key = v_key;
            CONTINUE WHEN v_before IS NOT DISTINCT FROM v_value;
            INSERT INTO public.system_settings (setting_key, setting_value, updated_at, updated_by)
            VALUES (v_key, coalesce(v_value, ''), clock_timestamp(), v_actor)
            ON CONFLICT (setting_key) DO UPDATE
            SET setting_value = excluded.setting_value, updated_at = excluded.updated_at,
                updated_by = excluded.updated_by;
            IF v_key = 'company_logo' THEN
                v_before := md5(v_before);
                v_value := md5(v_value);
            END IF;
            v_old := v_old || jsonb_build_object(v_key, v_before);
            v_new := v_new || jsonb_build_object(v_key, v_value);
        END LOOP;
        IF v_new <> '{}' THEN
            INSERT INTO public.audit_logs
                (user_id, action, entity_type, old_values, new_values, details)
            VALUES (v_actor, 'UPDATE_SYSTEM_SETTINGS', 'system_settings', v_old, v_new,
                    'System settings changed');
        END IF;
    END;
    $function$
""" % "\n".join(f"                WHEN '{key}' THEN {rule}" for key, rule in RULES.items())

BEFORE = "        INSERT INTO public.approvals (transaction_id, requested_by)"
LIMIT = """        IF EXISTS (SELECT 1 FROM public.transactions t, public.system_settings s
                   WHERE t.transaction_id = p_transaction_id
                     AND s.setting_key = 'transfer_max_usd'
                     AND t.amount_usd > nullif(s.setting_value, '')::numeric) THEN
            RAISE EXCEPTION 'transfer_above_limit' USING ERRCODE = 'FX409';
        END IF;
"""


def _run(statement: str) -> None:
    # No driver parameters here, so that % stays as it is.
    op.get_bind().exec_driver_sql(statement.replace("%", "%%"))


def _edit_limit(old: str, new: str) -> None:
    """CREATE OR REPLACE keeps the owner and the grants."""
    definition = op.get_bind().exec_driver_sql(
        "SELECT pg_get_functiondef("
        "'finex_private.request_transfer_approval(integer)'::regprocedure)").scalar_one()
    if "\r\n" in definition:
        old, new = old.replace("\n", "\r\n"), new.replace("\n", "\r\n")
    if definition.count(old) != 1:
        raise RuntimeError("request_transfer_approval differs from the reviewed version")
    _run(definition.replace(old, new))


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    op.execute("ALTER TABLE public.system_settings"
               " ADD COLUMN updated_by integer REFERENCES public.users (user_id)")
    _run(SET)
    _edit_limit(BEFORE, LIMIT + BEFORE)
    op.execute(f"REVOKE ALL ON FUNCTION {SIGNATURE} FROM PUBLIC")
    op.execute(f"""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finex_app') THEN
                GRANT EXECUTE ON FUNCTION {SIGNATURE} TO finex_app;
            END IF;
        END $$
    """)


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    _edit_limit(LIMIT + BEFORE, BEFORE)
    op.execute(f"DROP FUNCTION {SIGNATURE}")
    keys = ", ".join(f"'{key}'" for key in RULES if key not in KEPT)
    op.execute(f"DELETE FROM public.system_settings WHERE setting_key IN ({keys})")
    op.execute("ALTER TABLE public.system_settings DROP COLUMN updated_by")
