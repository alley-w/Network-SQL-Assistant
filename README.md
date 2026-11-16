# Network SQL Assistant

Ask monitoring questions in plain English, review the generated SQL, and explore
read-only results. Start with simulated SolarWinds Orion data on your laptop;
no work credentials or live Orion access are needed.

## Try the free demo

With Docker Desktop running:

```sh
docker compose up --build -d web
```

Open [localhost:8501](http://localhost:8501).

1. Select **SolarWinds Orion demo** in the sidebar.
2. Open **Ask a question** and keep **Guided offline demo** selected.
3. Choose a question, review its reference SQL, and run it.
4. Select **SolarWinds operations demo** for alert history, acknowledgment, response
   time, and packet-loss investigations. See [the operational guide](docs/operations.md).
5. Select **SolarWinds Orion week demo** and open **Monitoring overview** for
   a longer series with CPU spikes and missing measurements.

These flows make **no model requests**. Reviewed demo SQL is explicitly labeled;
it is not presented as AI-generated output.

## Workspace

| Page | What it does |
| --- | --- |
| Monitoring overview | Site/device filters, inclusive UTC dates, summary metrics, and CPU/memory charts |
| Alert analysis | Open/unacknowledged alerts, trigger trends, activity rankings, and measurements around a trigger |
| Response time and loss | Milliseconds, packet loss, missing values, and defined p95 calculations |
| Ask a question | Free guided examples or explicit model generation, SQL review, execution, and CSV export |
| Explore data | Table previews, record counts, and the queryable schema |
| Import data | Local JSON validation and immutable normalized/Orion snapshots |
| Evaluation results | Historical model runs and offline reference checks, with failure filtering |

Dataset selection belongs to the browser session. Changing it clears old answers
and cached SQL; it does not change another session or rewrite `.env`.

### Included datasets

- **Synthetic SQL lab:** 3 sites, 6 devices, 1,008 reproducible hourly samples.
- **SolarWinds Orion demo:** 2 simulated sites, 3 devices, 6 recorded averages;
  16 verified reference questions and four unsupported examples.
- **SolarWinds operations demo:** the week dataset plus 12 alert occurrences,
  1,171 network records, a fixed snapshot anchor, and 21 verified reference questions.
- **SolarWinds Orion week demo:** 3 simulated sites, 8 inventory devices,
  1,171 records from 7 devices, intentional gaps, and repeatable spike patterns.

All bundled dates are November 2026 in UTC. Missing measurements are not outage
records. Historical Orion averages do not reveal instantaneous peaks.

## Use a model

Copy `.env.example` to `.env` and configure `LLM_BASE_URL`, `LLM_MODEL`, and
`LLM_API_KEY` as needed. Restart the web service after changing the configuration.
Choose **Ask a model** in the small Orion demo or use the question form on another
dataset. Click **Generate SQL**, review it, then click **Run query**.

Hosted generation may incur provider charges. Identical requests can reuse up to
ten SQL answers within the same browser session. **Request a fresh model answer**
explicitly bypasses that cache. Errors are not cached. Query execution, charting,
imports, and downloads make no model requests.

The provider receives schema, metric meaning, and your question—not monitoring
result rows. Keys stay in the server environment. Never commit `.env`.

## Import data

The Import data page accepts normalized JSON or two Orion response files.
See [SolarWinds mapping and import instructions](docs/solarwinds.md).
Every successful import creates a new local database; existing files are never
overwritten. Imports validate references, percentages, identifiers, and timestamps.
They do not anonymize source data.

## Verify offline

```sh
docker compose run --build --rm lab python -m unittest discover -v
docker compose run --rm lab python evaluate.py
docker compose run --rm lab python -m tools.verify_orion
docker compose run --rm lab python -m tools.verify_operations
docker compose run --rm lab python generate.py --preview "How many devices are monitored?"
```

All tests use synthetic data and a fake local model provider. No API key is needed.
A longer service-level concurrency check is available with:

```sh
docker compose run --rm lab python -m tools.soak --duration 60 --report data/soak-report.json
```

It checks concurrent snapshot reads, demo setup, and atomic report publication.
It does not measure live Orion compatibility or language-model accuracy.

## Structure and boundaries

`network_sql/` holds application code; `adapters/` maps vendor exports into the
shared data model; `tests/` holds offline regression tests. Root Python files are
small entry points that preserve the original terminal commands.

See [architecture](docs/architecture.md) for the module map and execution controls.
[Project notes](docs/project-notes.md) preserve earlier setup details, benchmark
results, and the learning path.

This is a local prototype: it binds to loopback and has no authentication.
The SQLite executor blocks writes, schema changes, metadata access, attachments,
and multiple statements. It caps returned rows and cooperatively interrupts
expensive queries. These controls do not prove the SQL answers the question
correctly and are not a production isolation boundary.

**Live Orion connectivity and model accuracy on real monitoring data remain unverified.**
