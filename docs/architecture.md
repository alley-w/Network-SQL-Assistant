# Architecture

The application keeps UI, vendor mapping, SQL generation, and execution separate.
Both the terminal and browser use the same database and executor code.

```text
Orion exports ── adapter ── normalized snapshot ── read-only executor ── results
                                      │                  ▲
                                      └─ schema ─ model ─┘
                                                SQL review
```

## Module map

| Module | Responsibility |
| --- | --- |
| `database.py` | Demo schema and reproducible synthetic records |
| `source.py` | Configured snapshot lookup, schema validation, source descriptions |
| `workspace.py` | Database selection, prompt construction and restricted execution |
| `datasets.py` | Session-local dataset selection and bundled demo preparation |
| `adapters/solarwinds.py` | Orion response mapping and explicit timezone conversion |
| `import_snapshot.py`, `uploads.py` | Validate records and publish immutable snapshots |
| `metadata.py` | Vendor-neutral source and metric provenance |
| `dates.py` | Resolve supported relative calendar days using a supplied UTC date |
| `llm.py` | Message construction, reply cleanup and OpenAI-compatible HTTP requests |
| `network_prompt.py` | Snapshot-specific rules, unavailable measurements, join keys and example queries |
| `repair.py` | Schema-only correction hints and the single optional retry |
| `generation_cache.py` | Bounded session-owned SQL reuse |
| `executor.py` | Engine-level query authorization, limits, and read-only connections |
| `reporting.py` | Shared SQL validation for MySQL and SQL Server |
| `monitoring.py` | Parameterized dashboard queries |
| `dashboard.py`, `ui.py`, `views.py`, `import_view.py`, `demo.py` | Streamlit pages |
| `evaluate_model.py`, `evaluation_io.py` | Model scoring, reference checks, validated atomic reports |
| `week_demo.py` | A deterministic longer Orion-shaped dataset |

## Data contract

`sites` → `devices` → `device_metrics`. Optional operational tables add recorded
response/loss values, alert definitions and occurrences, and an explicit snapshot
anchor; see [operational semantics](operations.md). Device IDs and timestamps identify metric
records. CPU and memory are percentages. A metric row is not an incident, outage,
or interface-utilization observation.

Internal provenance records identify simulated Orion data and interval-average
semantics. They are excluded from the model's queryable schema and denied by the
executor. The shared importer accepts provenance from adapters rather than
containing vendor-specific field mappings.

## Generation and execution

The model sees only the available application table definitions (including optional
alert/network tables), metric meaning,
resolved question, and explicit UTC reference context. The network prompt adapts to
the tables in the selected snapshot. Alert and response-time rules appear only when
those tables exist; otherwise they are listed as not recorded, so the model is told to
return `UNSUPPORTED`. Its example queries are authored, run in tests against the demo
snapshots, and must not repeat an evaluation question or answer. Generation and
execution are separate user actions. Prompt instructions do not enforce database permissions.

SQLite opens generated queries with `mode=ro`, query-only mode, an authorizer,
restricted reporting functions, expression/value/SQL-length limits, and a
cooperative two-second progress budget. Results contain at most 100 rows. Binary and non-finite numeric results are
rejected before table rendering or JSON report serialization.
Dashboard summaries aggregate all matching rows; chart/table previews identify
when only the latest 100 records are shown.

Provider redirects are refused. Error messages do not include provider response
bodies. Responses are capped at 1 MB, and failures are not automatically retried.
SQL reuse is limited to ten answers in the current browser session; provider and
prompt context determine the cache key. Changing datasets clears the cache.

A single Markdown block around the SQL is removed, and a reply that opens with
`UNSUPPORTED` is treated as a refusal. Replies with several code blocks are left
unchanged for review. A column or table error can produce one correction request.
Its hint is rebuilt from the selected schema because SQLite's own message can repeat
literals from the query.

## Evaluation claims

**Model evaluation** generates SQL and compares returned rows with expected rows.
It distinguishes incorrect results, execution errors, provider failures, and
incorrect abstention. With `--repair`, first-attempt and corrected scores are
reported separately. Application date clarification is reported separately from
model decisions. Column aliases are not scored; row order is significant.

**Reference SQL verification** executes supplied SQL directly. It never goes
through question interpretation or calls a model. Unsupported questions and
answerable questions without reference SQL are counted as untested, not passed.
Reports include the question-set hash, snapshot hash, evaluation mode, timestamp,
and per-case results. Atomic publishing prevents readers seeing partial writes.

Small authored examples are development tests, not an independent benchmark.
A result match on a single dataset does not prove semantic correctness.

## Extending the project

Add each monitoring vendor under `adapters/`; emit the normalized contract and
source metadata. Keep network authentication and export paging separate from
record mapping. Confirm aggregation, timezone, and custom-property meanings
before claiming compatibility with a live source.

Keep Streamlit while a local Python UI meets the need. A future FastAPI frontend
can call the same generation, import, and execution services. A server deployment
would additionally need authentication, authorization, job/process isolation,
resource controls, and deployment-specific review.


Demo answers remain in session state across reruns and downloads. Overview filters
survive page navigation and are cleared when the dataset changes. CSV downloads
escape formula-like text cells while retaining numeric values; overview exports
contain only displayed records with explicit UTC timestamps.

Saved evaluation reports retain the dataset from their recorded run. The sidebar
dataset selector changes workspace queries; it does not rerun or rescore reports.
