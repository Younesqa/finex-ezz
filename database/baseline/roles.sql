-- The roles that the schema, the migrations and the privileges name. Belongs to the whole
-- PostgreSQL server, so it can be run again. None of these roles can sign in, and there is
-- no password here. The logins are:
--   finex_app_login      the API        (database/finex_app_privileges.sql)
--   so_<first>_<last>    a System Owner (database/finex_system_owner.sql)
DO $do$
DECLARE
    v_role text;
BEGIN
    FOREACH v_role IN ARRAY ARRAY[
        'finex_app',            -- what the API may do
        'finex_posting_api',    -- may call api_post_exchange
        'finex_posting_owner',  -- owns api_post_exchange
        'finex_cashbox_owner',  -- owns record_cashbox_movement
        'finex_system_owner'    -- recovers managers
    ] LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = v_role) THEN
            EXECUTE format('CREATE ROLE %I NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE '
                           'NOREPLICATION NOBYPASSRLS', v_role);
        END IF;
    END LOOP;
END $do$;
