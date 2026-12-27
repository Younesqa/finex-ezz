-- The role of the System Owner: recovers managers and appoints the first manager of a branch.
-- Run as the database owner in the FinEx database, after revision c9e3f7b1d264. It can be run
-- again. It creates no login and no password.
--
-- Then create one personal login per System Owner, so that every event names a person:
--     CREATE ROLE so_first_last LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION
--         NOBYPASSRLS CONNECTION LIMIT 2 IN ROLE finex_system_owner;
--     \password so_first_last
-- \password asks for the password and sends only its hash. Let the person type it. Never put
-- it in a file, in Git, in .env or in a command.
-- To withdraw the right:  ALTER ROLE so_first_last NOLOGIN;  and keep the role, because the
-- events name it. Never make a System Owner a member of finex_app: the functions refuse that.
--
-- The System Owner works with:  python -m app.system_owner --help
BEGIN;

DO $do$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'finex_system_owner') THEN
        CREATE ROLE finex_system_owner NOLOGIN;
    END IF;
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO finex_system_owner', current_database());
END $do$;

GRANT USAGE ON SCHEMA public TO finex_system_owner;
GRANT EXECUTE ON FUNCTION
    public.finex_owner_recover_manager(integer, text, text, text),
    public.finex_owner_appoint_first_manager(integer, text, integer, text, text)
TO finex_system_owner;

COMMIT;
