-- Run once as the database owner, then set a password for the reader role.
BEGIN;

CREATE ROLE nyc_agent_reader LOGIN NOINHERIT NOSUPERUSER NOCREATEDB
    NOCREATEROLE NOREPLICATION NOBYPASSRLS;
ALTER ROLE nyc_agent_reader SET statement_timeout = '5s';
ALTER ROLE nyc_agent_reader SET default_transaction_read_only = on;
ALTER ROLE nyc_agent_reader SET search_path = pg_catalog, public;

DO $$
BEGIN
    EXECUTE format('REVOKE TEMPORARY ON DATABASE %I FROM PUBLIC', current_database());
END
$$;

GRANT USAGE ON SCHEMA public TO nyc_agent_reader;
GRANT SELECT ON public.crashes_clean, public.persons_clean, public.vehicles_clean
    TO nyc_agent_reader;

COMMIT;
