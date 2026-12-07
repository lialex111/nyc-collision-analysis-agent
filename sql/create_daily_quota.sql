-- Run once as the database owner, then set a password for the quota role.
BEGIN;

CREATE ROLE nyc_quota_limiter LOGIN NOINHERIT NOSUPERUSER NOCREATEDB
    NOCREATEROLE NOREPLICATION NOBYPASSRLS;
ALTER ROLE nyc_quota_limiter SET statement_timeout = '5s';
ALTER ROLE nyc_quota_limiter SET lock_timeout = '5s';

CREATE SCHEMA agent_quota;
REVOKE ALL ON SCHEMA agent_quota FROM PUBLIC;

CREATE TABLE agent_quota.daily_usage (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    quota_day date,
    request_count integer NOT NULL CHECK (request_count BETWEEN 0 AND 100)
);
INSERT INTO agent_quota.daily_usage (singleton, quota_day, request_count)
VALUES (true, NULL, 0);

CREATE FUNCTION agent_quota.reserve_request() RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog
AS $$
DECLARE
    current_day date;
    stored_day date;
    stored_count integer;
BEGIN
    SELECT quota_day, request_count INTO STRICT stored_day, stored_count
    FROM agent_quota.daily_usage WHERE singleton = true FOR UPDATE;

    current_day := (clock_timestamp() AT TIME ZONE 'UTC')::date;
    IF stored_day IS DISTINCT FROM current_day THEN
        UPDATE agent_quota.daily_usage
        SET quota_day = current_day, request_count = 1
        WHERE singleton = true;
        RETURN true;
    END IF;

    IF stored_count >= 100 THEN
        RETURN false;
    END IF;

    UPDATE agent_quota.daily_usage
    SET request_count = stored_count + 1
    WHERE singleton = true;
    RETURN true;
END;
$$;

REVOKE ALL ON FUNCTION agent_quota.reserve_request() FROM PUBLIC;
GRANT USAGE ON SCHEMA agent_quota TO nyc_quota_limiter;
GRANT EXECUTE ON FUNCTION agent_quota.reserve_request() TO nyc_quota_limiter;

COMMIT;
