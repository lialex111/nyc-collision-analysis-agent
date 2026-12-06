# NYC Collision Analysis Agent

A SQL + Python analysis agent for NYC Open Data motor vehicle collision
records. The goal is to let people ask questions in plain language, inspect
the SQL used to answer them, and run bounded Python analyses over query
results. The planned deployment target is Google Cloud Run.

## Data sources

The project uses the three related NYC Open Data tables:

| Table | Row represents | Dataset ID |
| --- | --- | --- |
| Crashes | One collision event | [`h9gi-nx95`](https://data.cityofnewyork.us/Public-Safety/Motor-Vehicle-Collisions-Crashes/h9gi-nx95) |
| Vehicles | One vehicle involved in a collision | [`bm4k-52h4`](https://data.cityofnewyork.us/Public-Safety/Motor-Vehicle-Collisions-Vehicles/bm4k-52h4) |
| Persons | One person involved in a collision | [`f55k-p6yu`](https://data.cityofnewyork.us/Public-Safety/Motor-Vehicle-Collisions-Person/f55k-p6yu) |

Each dataset has its own grain. Join vehicle and person records to crashes
using their `collision_id` and the crash table's `unique_id`; joining the
tables without accounting for their different grains can multiply crash
counts. The data is maintained by NYC and may be updated or corrected.

Data is available through the
[NYC Open Data Socrata API](https://dev.socrata.com/). Do not commit downloaded
source data or API tokens; keep local extracts and credentials out of Git.

## Planned request flow

1. Retrieve the relevant table and column descriptions for the question.
2. Generate read-only SQL against the approved schema.
3. Validate and execute SQL with row, time, and resource limits.
4. If needed, send only the bounded query result to an isolated Python
   execution service.
5. Return the answer with the SQL and relevant data caveats.

The API and Python executor must be separate trust boundaries. Never run
model-generated or user-supplied Python in the API process. The executor must
receive no application credentials, have no network egress, use an ephemeral
filesystem, and enforce CPU, memory, wall-clock, input-size, and output-size
limits. Do not enable Python execution in a deployment until those controls
are implemented and tested.

## Initial project decisions

- **Application/runtime:** Python API deployed on Cloud Run.
- **Analysis:** SQL for selecting and aggregating collision data; Python for
  optional analysis of bounded SQL results.
- **Data platform and model provider:** To be selected before implementing
  ingestion and natural-language query generation.
- **Execution isolation:** A separately deployed, credential-free sandbox
  service; not `exec` or a subprocess inside the API container.

## Development status

This repository is the project starting point. The ingestion pipeline, query
agent, isolated executor, deployment configuration, and tests are not
implemented yet.

## Next steps

- Choose the SQL storage/warehouse and model provider.
- Define an incremental ingestion strategy for all three Socrata datasets.
- Add a curated schema and read-only SQL validation.
- Implement the isolated Python executor and verify its limits and network
  restrictions.
- Add Cloud Run deployment configuration and end-to-end tests.
