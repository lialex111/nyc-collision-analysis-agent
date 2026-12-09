# NYC Collision Analysis Agent

Ask questions about New York City traffic crashes in plain English, and get answers backed by
real data.

The app uses public crash records from NYC Open Data, covering the crashes
themselves, the vehicles involved, and the people involved. Type a question like "Which
borough had the most pedestrian injuries in 2025?" and an AI assistant looks up the answer
in the data, runs any calculations it needs, and replies with a short explanation and, when
helpful, a chart.

You can watch it work: each step it takes appears on screen as it happens, so you can see
exactly how it reached its answer.

## Demo

**[Try the live demo here!](https://nyc-collision-agent.vercel.app/)**

![Demo of the NYC collision analysis agent](assets/nyc_query_demo.gif)

## Evaluation results

I measured the agent on a 30-question held-out test set, using GPT-6 Luna as the judge,
and compared a baseline run against an improved run on the same questions.

| Metric | Before | After |
| --- | --- | --- |
| Task success | 16/30 (53%) | 27/30 (90%) |
| Valid tool calls | 85/121 (70%) | 118/119 (99%) |
| Mean latency | 11.0 s | 7.8 s |
| Agent model cost (30 questions) | $0.034 | $0.016 |

Across the 30 paired questions, the improved version won 11 and lost none; the other 19 tied. 
The 95% confidence interval for the gain in success rate, based on the paired differences, is 
+19 to +54 percentage points.

**What changed between the runs**

- **Model:** switched the agent from GPT-4o mini to GPT-6 Luna. Luna did best in earlier
 paired comparisons of GPT mini models against GPT-4o mini.
- **System prompt:** added rules targeting failures found on the dev set, then measured the effect on the separate test set
  - Explain relevant data limitations, including what a failed match can't establish.
  - A collision-only join doesn't identify a person's vehicle.
  - Reported contributing factors are not verified causes or distinct-crash counts.
  - Several raw contributing-factor categories are merged into null in the clean views.

The full comparison is in
[`results/paired_comparison_20261207.json`](results/paired_comparison_20261207.json). See
[Graded evaluation tasks](#graded-evaluation-tasks) to run it yourself.


## Architecture

A question goes from the browser to a FastAPI service on Cloud Run, where a LangGraph agent answers 
it by querying a frozen snapshot of NYC collision data and, when needed, running Python in a sandbox. 
Every step streams back to the UI as it happens.

```mermaid
flowchart LR
user(["User"])

subgraph vercel["Vercel"]
   ui["React + TypeScript UI<br/>Vite, Recharts<br/>parses typed SSE events"]
end

subgraph gcp["Google Cloud"]
   secrets["Secret Manager<br/>API keys, DB URLs"]
   subgraph cloudrun["Cloud Run: nyc-collision-api"]
       api["FastAPI<br/>POST /chat/stream"]
       quota_check["Daily quota<br/>100 total, 10 per IP"]
       subgraph agent_graph["LangGraph StateGraph"]
           agent_node["agent node<br/>streams one model turn"]
           tools_node["tools node<br/>one tool call per step<br/>max 8 steps, 8 tool calls, 60s"]
       end
       subgraph tools["Tools"]
           schema_tools["list_tables<br/>describe_table"]
           run_sql["run_sql<br/>one validated SELECT<br/>100-row cap"]
           run_python["run_python"]
           create_chart["create_chart<br/>validated chart data"]
       end
   end
   gcm["Cloud Monitoring<br/>5xx, P95 latency, model cost"]
end

subgraph neon["Neon Postgres"]
   quota_db[("agent_quota<br/>quota role")]
   views[("clean views<br/>read-only role, 5s timeout")]
   raw[("raw tables<br/>frozen snapshot")]
end

subgraph external["External services"]
   openrouter["OpenRouter<br/>model set by OPENROUTER_MODEL"]
   e2b["E2B sandbox<br/>no internet"]
   langfuse["Langfuse (optional)<br/>traces, feedback scores"]
end

user --> ui
ui -->|"question"| api
api -.->|"typed SSE events"| ui
api --> quota_check --> quota_db
api --> agent_node
agent_node <-->|"streamed chat completions"| openrouter
agent_node -->|"tool calls"| tools_node
tools_node -->|"untrusted tool output"| agent_node
tools_node --> schema_tools & run_sql & run_python & create_chart
schema_tools --> views
run_sql --> views
views --> raw
run_python -->|"last SQL result as CSV"| e2b
secrets -.-> cloudrun
cloudrun -.->|"model_usage logs"| gcm
agent_graph -.->|"traces"| langfuse
ui -.->|"feedback"| langfuse

classDef person fill:#F3F4F6,stroke:#4B5563,color:#111827
classDef client fill:#DBEAFE,stroke:#2563EB,color:#1E3A8A
classDef service fill:#E0E7FF,stroke:#4F46E5,color:#1E1B4B
classDef agent fill:#EDE9FE,stroke:#7C3AED,color:#2E1065
classDef tool fill:#FFEDD5,stroke:#EA580C,color:#7C2D12
classDef data fill:#D1FAE5,stroke:#059669,color:#064E3B
classDef external fill:#FEF3C7,stroke:#D97706,color:#78350F
classDef ops fill:#F1F5F9,stroke:#64748B,color:#0F172A

class user person
class ui client
class api,quota_check service
class agent_node,tools_node agent
class schema_tools,run_sql,run_python,create_chart tool
class quota_db,views,raw data
class openrouter,e2b,langfuse external
class secrets,gcm ops

style vercel fill:#2563EB1A,stroke:#2563EB,stroke-width:1px
style gcp fill:#64748B14,stroke:#64748B,stroke-width:1px
style cloudrun fill:#4F46E514,stroke:#4F46E5,stroke-width:1px
style agent_graph fill:#7C3AED1A,stroke:#7C3AED,stroke-width:1px
style tools fill:#EA580C1A,stroke:#EA580C,stroke-width:1px
style neon fill:#0596691A,stroke:#059669,stroke-width:1px
style external fill:#D977061A,stroke:#D97706,stroke-width:1px
```

## Deployment tools

The project uses Neon for its PostgreSQL database, Google Cloud Run for the backend API service, and
Vercel for the frontend. The API is built with Docker and Cloud Build, and
credentials are stored in Google Secret Manager.

The Google Cloud Monitoring dashboard tracks API 5xx errors, P95 latency, and reported model cost.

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
