-- Create typed, documented views of the raw collision tables, including local
-- crash timestamps and normalized vehicle types and contributing factors.
BEGIN;

CREATE VIEW public.crashes_clean AS
SELECT
    collision_id,
    to_date(crash_date, 'MM/DD/YYYY') AS crash_date,
    crash_time::time AS crash_time,
    to_date(crash_date, 'MM/DD/YYYY') + crash_time::time AS crash_ts,
    nullif(trim(borough), '') AS borough,
    nullif(trim(zip_code), '') AS zip_code,
    nullif(latitude, '')::double precision AS latitude,
    nullif(longitude, '')::double precision AS longitude,
    nullif(trim(on_street_name), '') AS on_street_name,
    nullif(trim(off_street_name), '') AS off_street_name,
    nullif(trim(cross_street_name), '') AS cross_street_name,
    nullif(number_of_persons_injured, '')::integer AS number_of_persons_injured,
    nullif(number_of_persons_killed, '')::integer AS number_of_persons_killed,
    nullif(number_of_pedestrians_injured, '')::integer AS number_of_pedestrians_injured,
    nullif(number_of_pedestrians_killed, '')::integer AS number_of_pedestrians_killed,
    nullif(number_of_cyclist_injured, '')::integer AS number_of_cyclist_injured,
    nullif(number_of_cyclist_killed, '')::integer AS number_of_cyclist_killed,
    nullif(number_of_motorist_injured, '')::integer AS number_of_motorist_injured,
    nullif(number_of_motorist_killed, '')::integer AS number_of_motorist_killed
FROM public.crashes;

CREATE VIEW public.persons_clean AS
SELECT
    collision_id,
    person_id,
    vehicle_id,
    to_date(crash_date, 'MM/DD/YYYY') AS crash_date,
    crash_time::time AS crash_time,
    to_date(crash_date, 'MM/DD/YYYY') + crash_time::time AS crash_ts
FROM public.persons;

CREATE VIEW public.vehicles_clean AS
SELECT
    unique_id,
    collision_id,
    vehicle_id,
    nullif(trim(vehicle_type), '') AS vehicle_type,
    CASE
        WHEN lower(trim(vehicle_type)) IN ('sedan', '4 dr sedan', '2 dr sedan') THEN 'sedan'
        ELSE nullif(lower(trim(vehicle_type)), '')
    END AS vehicle_type_normalized,
    nullif(replace(vehicle_occupants, ',', ''), '')::integer AS vehicle_occupants,
    CASE
        WHEN lower(trim(contributing_factor_1)) IN ('does not apply', 'unspecified') THEN NULL
        ELSE nullif(trim(contributing_factor_1), '')
    END AS contributing_factor_1,
    CASE
        WHEN lower(trim(contributing_factor_2)) IN ('does not apply', 'unspecified') THEN NULL
        ELSE nullif(trim(contributing_factor_2), '')
    END AS contributing_factor_2
FROM public.vehicles;

COMMENT ON COLUMN public.crashes_clean.collision_id IS 'Text identifier for the collision; links to persons and vehicles.';
COMMENT ON COLUMN public.crashes_clean.crash_date IS 'Date of the collision in NYC local time.';
COMMENT ON COLUMN public.crashes_clean.crash_time IS 'Time of the collision in NYC local time.';
COMMENT ON COLUMN public.crashes_clean.crash_ts IS 'Collision date and time in NYC local time, without a time zone.';
COMMENT ON COLUMN public.crashes_clean.borough IS 'Reported NYC borough; null when not reported.';
COMMENT ON COLUMN public.crashes_clean.zip_code IS 'Reported ZIP code as text; null when not reported.';
COMMENT ON COLUMN public.crashes_clean.latitude IS 'Reported latitude; zero coordinates may indicate missing location.';
COMMENT ON COLUMN public.crashes_clean.longitude IS 'Reported longitude; zero coordinates may indicate missing location.';
COMMENT ON COLUMN public.crashes_clean.on_street_name IS 'Street on which the collision occurred, when reported.';
COMMENT ON COLUMN public.crashes_clean.off_street_name IS 'Cross street at the collision, when reported.';
COMMENT ON COLUMN public.crashes_clean.cross_street_name IS 'Address or street location supplied when no intersection is recorded.';
COMMENT ON COLUMN public.crashes_clean.number_of_persons_injured IS 'Reported total number of people injured in the collision.';
COMMENT ON COLUMN public.crashes_clean.number_of_persons_killed IS 'Reported total number of people killed in the collision.';
COMMENT ON COLUMN public.crashes_clean.number_of_pedestrians_injured IS 'Reported number of pedestrians injured in the collision.';
COMMENT ON COLUMN public.crashes_clean.number_of_pedestrians_killed IS 'Reported number of pedestrians killed in the collision.';
COMMENT ON COLUMN public.crashes_clean.number_of_cyclist_injured IS 'Reported number of cyclists injured in the collision.';
COMMENT ON COLUMN public.crashes_clean.number_of_cyclist_killed IS 'Reported number of cyclists killed in the collision.';
COMMENT ON COLUMN public.crashes_clean.number_of_motorist_injured IS 'Reported number of motorists injured in the collision.';
COMMENT ON COLUMN public.crashes_clean.number_of_motorist_killed IS 'Reported number of motorists killed in the collision.';

COMMENT ON COLUMN public.persons_clean.collision_id IS 'Text identifier for the collision; links to crashes and vehicles.';
COMMENT ON COLUMN public.persons_clean.person_id IS 'Text identifier assigned to the person involved.';
COMMENT ON COLUMN public.persons_clean.vehicle_id IS 'Text identifier of the associated vehicle, when reported.';
COMMENT ON COLUMN public.persons_clean.crash_date IS 'Date of the collision in NYC local time.';
COMMENT ON COLUMN public.persons_clean.crash_time IS 'Time of the collision in NYC local time.';
COMMENT ON COLUMN public.persons_clean.crash_ts IS 'Collision date and time in NYC local time, without a time zone.';

COMMENT ON COLUMN public.vehicles_clean.unique_id IS 'Text identifier for the vehicle record.';
COMMENT ON COLUMN public.vehicles_clean.collision_id IS 'Text identifier for the collision; links to crashes and persons.';
COMMENT ON COLUMN public.vehicles_clean.vehicle_id IS 'Text identifier assigned to the vehicle; links to persons.';
COMMENT ON COLUMN public.vehicles_clean.vehicle_type IS 'Reported vehicle type with surrounding whitespace removed.';
COMMENT ON COLUMN public.vehicles_clean.vehicle_type_normalized IS 'Lowercase vehicle type; Sedan, 4 dr sedan, and 2 dr sedan are grouped as sedan.';
COMMENT ON COLUMN public.vehicles_clean.vehicle_occupants IS 'Reported vehicle occupant count; comma separators are removed, but implausible source values remain.';
COMMENT ON COLUMN public.vehicles_clean.contributing_factor_1 IS 'First reported contributing factor; Does Not Apply and Unspecified are null.';
COMMENT ON COLUMN public.vehicles_clean.contributing_factor_2 IS 'Second reported contributing factor; Does Not Apply and Unspecified are null.';

COMMIT;
