-- Applied to the development database ezz_finex_db on 2026-12-21. Least privileges for the API account.
-- Run once as the database owner, after revision e5b9c1f04a37. The API then connects
-- as finex_app_login; migrations keep using the owner account.
-- Set the password separately (psql: \password finex_app_login). Never store it in Git.
-- finex_app already has SELECT on the older tables and EXECUTE on the finex_api_*
-- transfer functions. It gets no write access to transactions, cashboxes, cash
-- movements or the journal: money moves only through finex_api_* functions.
-- Revisions a7d3e9f20c64 and c5e1f8a2d394 later revoke its SELECT on cashboxes,
-- cashbox_transactions, cashbox_journal_links, journal_entries, journal_entry_lines,
-- expenses, v_cashbox_accounting_audit, accounting_valuation_rates and audit_logs: it
-- reads them only through finex_api_* functions that check the caller's branch.
-- Do not grant those back when running this file again.
--
-- For a new database backend/build_database.py runs this file, exactly after revision
-- e5b9c1f04a37. Never run it on a later one: it would also give back write access that
-- a4d8e2c6b193 and others have taken away.
BEGIN;

DO $do$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finex_app_login') THEN
        CREATE ROLE finex_app_login LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION
            NOBYPASSRLS IN ROLE finex_app;
    END IF;
END $do$;

-- Records that the API creates and edits
GRANT SELECT, INSERT, UPDATE ON
    public.users,
    public.branches,
    public.customers,
    public.beneficiaries,
    public.exchange_rates,
    public.auth_sessions,
    public.auth_refresh_tokens,
    public.password_reset_requests,
    public.attendance_records,
    public.attendance_qr_tokens
TO finex_app;
GRANT DELETE ON public.attendance_qr_tokens TO finex_app;  -- expired codes

-- Append-only history and audit
GRANT SELECT, INSERT ON
    public.auth_audit_events,
    public.user_audit_events,
    public.user_branch_history,
    public.user_wage_history,
    public.customer_audit_events,
    public.exchange_rate_history,
    public.idempotency_records
TO finex_app;

-- The only two serial keys; the other tables use identity columns
GRANT USAGE ON SEQUENCE
    public.auth_audit_events_event_id_seq,
    public.password_reset_requests_request_id_seq
TO finex_app;

-- Transfers
GRANT SELECT, UPDATE (receiving_branch_id) ON public.transfer_details TO finex_app;
GRANT EXECUTE ON FUNCTION
    public.find_transfer_by_qr(character varying),
    public.find_transfer_by_reference(character varying),
    public.finex_api_deposit_owner_capital(integer, integer, numeric, uuid, text)
TO finex_app;

COMMIT;
