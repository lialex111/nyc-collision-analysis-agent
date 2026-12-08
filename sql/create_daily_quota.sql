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

CREATE TABLE agent_quota.daily_ip_usage (
    client_ip inet PRIMARY KEY,
    quota_day date NOT NULL,
    request_count integer NOT NULL CHECK (request_count BETWEEN 1 AND 10)
);
CREATE INDEX daily_ip_usage_quota_day_idx
    ON agent_quota.daily_ip_usage (quota_day);

CREATE FUNCTION agent_quota.reserve_request(client_ip inet) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog
AS $$
DECLARE
    current_day date;
    stored_day date;
    stored_count integer;
    reserved_ip inet;
BEGIN
    IF client_ip IS NULL THEN
        RAISE EXCEPTION 'Client IP is required.';
    END IF;

    SELECT quota_day, request_count INTO STRICT stored_day, stored_count
    FROM agent_quota.daily_usage WHERE singleton = true FOR UPDATE;

    current_day := (clock_timestamp() AT TIME ZONE 'UTC')::date;
    IF stored_day IS DISTINCT FROM current_day THEN
        UPDATE agent_quota.daily_usage
        SET quota_day = current_day, request_count = 0
        WHERE singleton = true;
        DELETE FROM agent_quota.daily_ip_usage
        WHERE quota_day IS DISTINCT FROM current_day;
        stored_count := 0;
    END IF;

    IF stored_count >= 100 THEN
        RETURN false;
    END IF;

    INSERT INTO agent_quota.daily_ip_usage AS ip_usage (client_ip, quota_day, request_count)
    VALUES ($1, current_day, 1)
    ON CONFLICT ON CONSTRAINT daily_ip_usage_pkey DO UPDATE
    SET quota_day = EXCLUDED.quota_day,
        request_count = CASE
            WHEN ip_usage.quota_day IS DISTINCT FROM current_day THEN 1
            ELSE ip_usage.request_count + 1
        END
    WHERE ip_usage.quota_day IS DISTINCT FROM current_day
       OR ip_usage.request_count < 10
    RETURNING ip_usage.client_ip INTO reserved_ip;

    IF NOT FOUND THEN
        RETURN false;
    END IF;

    UPDATE agent_quota.daily_usage
    SET request_count = stored_count + 1
    WHERE singleton = true;

    RETURN true;
END;
$$;

REVOKE ALL ON FUNCTION agent_quota.reserve_request(inet) FROM PUBLIC;
GRANT USAGE ON SCHEMA agent_quota TO nyc_quota_limiter;
GRANT EXECUTE ON FUNCTION agent_quota.reserve_request(inet) TO nyc_quota_limiter;

COMMIT;
