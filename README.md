# NYC Collision Analysis Agent

## Run locally

Set `OPENROUTER_API_KEY` and `DATABASE_READONLY_URL` in the root `.env`.
Python analysis also requires `E2B_API_KEY`; Langfuse keys are optional.
Install the Python dependencies and start the API from the project root:

```
python -m pip install -r requirements.txt
python -m uvicorn src.api:app --host 127.0.0.1 --port 8000
```

In another terminal, with Node.js 22.18 or newer:

```
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173` to ask a question. Analysis steps expand to show
the SQL or Python and a result preview; step errors appear in their own cards.
The agent can also render line or bar charts with up to 100 data points.
To use a different API URL, set `VITE_API_URL` in `frontend/.env.local` before
starting or building the frontend. Vite variables are public, so do not put
secrets in them.

The API is for local development: it has no authentication or rate limit.
Do not expose it publicly without adding abuse protection and configuring CORS.

## Data sources

The project uses the three related NYC Open Data tables:

| Table | Row represents | Dataset ID |
| --- | --- | --- |
| Crashes | One collision event | [`h9gi-nx95`](https://data.cityofnewyork.us/Public-Safety/Motor-Vehicle-Collisions-Crashes/h9gi-nx95) |
| Vehicles | One vehicle involved in a collision | [`bm4k-52h4`](https://data.cityofnewyork.us/Public-Safety/Motor-Vehicle-Collisions-Vehicles/bm4k-52h4) |
| Persons | One person involved in a collision | [`f55k-p6yu`](https://data.cityofnewyork.us/Public-Safety/Motor-Vehicle-Collisions-Person/f55k-p6yu) |

## Filtered CSV exports

Run each SoQL query against its corresponding dataset and export the results as
CSV. These fixed dates include December 5, 2023 through December 5, 2026.
Keep the downloaded files and record the download date as the snapshot: the
source data changes daily, so refreshing it can change evaluation answers.
Store the downloaded CSVs in `data/raw/`; they are excluded from Git.

### Crashes

```sql
SELECT collision_id, crash_date, crash_time, borough, zip_code,
       latitude, longitude, on_street_name, off_street_name, cross_street_name,
       number_of_persons_injured, number_of_persons_killed,
       number_of_pedestrians_injured, number_of_pedestrians_killed,
       number_of_cyclist_injured, number_of_cyclist_killed,
       number_of_motorist_injured, number_of_motorist_killed
WHERE crash_date >= '2023-12-05T00:00:00'
  AND crash_date < '2026-12-06T00:00:00'
```

### Vehicles

```sql
SELECT unique_id, collision_id, vehicle_id, vehicle_type,
       vehicle_occupants, contributing_factor_1, contributing_factor_2
WHERE crash_date >= '2023-12-05T00:00:00'
  AND crash_date < '2026-12-06T00:00:00'
```

### Persons

```sql
SELECT collision_id, person_id, vehicle_id, crash_date, crash_time
WHERE crash_date >= '2023-12-05T00:00:00'
  AND crash_date < '2026-12-06T00:00:00'
```

## Data used by the agent

The agent uses a frozen snapshot of the three NYC Open Data datasets above.
The files were downloaded on December 5, 2026, with a crash-date filter from
December 5, 2023 through December 5, 2026. The latest crash date present in the
loaded snapshot is December 2, 2026; the snapshot is not refreshed automatically.

The selected fields include crash time and location, reported injury and
fatality counts, vehicle types and contributing factors, and person-record
identifiers with crash date and time. Crash timestamps are derived from the
reported date and time. Vehicle labels are normalized for analysis.

Source records may contain missing or inconsistent values. The person data
used here contains identifiers and crash date/time, but no demographics or
person-level injury details. Answers reflect the fields and snapshot available
to the agent, not every detail in the original records.

## Graded evaluation tasks

Run the 30-question test evaluation against the configured snapshot:

```powershell
python -m src.evaluation
```

Results are saved in `results/`. The evaluation makes live OpenRouter and
possibly E2B calls, which may incur charges.
