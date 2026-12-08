# NYC Collision Analysis Agent

## Deployment tools

The project uses Neon for its PostgreSQL database, Google Cloud Run for the backend API service, and
Vercel for the frontend. The API is built with Docker and Cloud Build, and
credentials are stored in Google Secret Manager.

The [Google Cloud Monitoring dashboard](https://console.cloud.google.com/monitoring/dashboards/custom/a57e24af-98fe-4727-a5c7-88f3b2043496?project=nyc-collision-analysis-agent)
tracks API 5xx errors, P95 latency, and reported model cost.

The public demo allows up to 100 requests per day, with a limit of 10 requests
per IP.

## App and development tools

The agent uses OpenRouter to access AI models and LangGraph to coordinate model
calls and analysis tools. When a question needs Python analysis, E2B runs the
code in a sandbox using results from the database. Langfuse can optionally
trace agent runs and tool activity.

The backend API uses FastAPI to accept questions and stream responses. The
frontend is built with React and TypeScript, with Vite handling the build and
Recharts displaying line and bar charts.

Input guardrails validate requests and tool arguments, while output validation checks
model responses. Tool results are treated as untrusted and checked for prompt injection.

We tune the system prompt on a development set and evaluate it on a separate, held-out
test set to reduce overfitting. Pytest runs the Python tests, and GitHub Actions runs
tests and evaluations whenever changes are pushed.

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

## Run locally

Use a local PostgreSQL database containing the collision snapshot
tables. Create the clean views with `sql/clean_views.sql`, then set up the
reader and quota roles using `sql/create_reader_role.sql` and
`sql/create_daily_quota.sql`. Set passwords for both roles. These setup scripts
are intended to be run once on a fresh setup.
For an existing quota database, run `sql/add_per_ip_daily_quota.sql` as the
database owner before deploying the API change.

Create a root `.env` using `.env.example` as a reference. Set
`DATABASE_READONLY_URL` and `QUOTA_DATABASE_URL` to the corresponding local
PostgreSQL role connections, and set `OPENROUTER_API_KEY` for model calls.
Python analysis also requires `E2B_API_KEY`; Langfuse keys are optional.
OpenRouter and E2B remain external services even when the app runs locally.

To enable user response feedback, set `LANGFUSE_PUBLIC_KEY` and
`LANGFUSE_SECRET_KEY` in the root `.env`, and set `VITE_LANGFUSE_PUBLIC_KEY` in
`frontend/.env.local`. The frontend key is exposed in the browser, so use a
public key with only the permissions needed for response feedback. Never put
the secret key in the frontend.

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
Answers support Markdown formatting, and the agent can also render line or bar
charts with up to 100 data points.
For local development, leave `VITE_API_URL` unset or set it to
`http://localhost:8000` in `frontend/.env.local` before starting the frontend.
Vite variables are public, so do not put secrets in them.

The API has no user authentication. The shared daily quota also applies to
local requests when using the configured quota database.

### Deploy the API to Cloud Run

From the repository root, build and deploy the image using
the project's Artifact Registry repository and Cloud Run service:

```
gcloud config set project nyc-collision-analysis-agent
gcloud builds submit --tag us-east5-docker.pkg.dev/nyc-collision-analysis-agent/cloud-run-source-deploy/nyc-collision-api .
gcloud run deploy nyc-collision-api --image us-east5-docker.pkg.dev/nyc-collision-analysis-agent/cloud-run-source-deploy/nyc-collision-api --region us-east5 --project nyc-collision-analysis-agent
```

### Deploy the frontend to Vercel

Set the project root directory to `frontend`. To deploy manually with the Vercel
CLI, run this from `frontend/`:

```
npx vercel link
npx vercel --prod
```

## Graded evaluation tasks

Run the 30-question test evaluation against the configured snapshot:

```powershell
python -m src.evaluation
```

Results are saved in `results/`. The evaluation makes live OpenRouter and
possibly E2B calls, which may incur charges.
