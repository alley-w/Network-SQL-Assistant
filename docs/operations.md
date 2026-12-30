# Alert and network-quality investigations

## Start without work access

Select **SolarWinds operations demo** in the sidebar. It is authored simulated
data, prepared locally through the Orion bundle adapter. No credentials or model
calls are required for the investigation pages or guided questions.

- **Alert analysis:** filter by site, severity, lifecycle state, and inclusive UTC trigger dates. Review trigger
  counts, open occurrences, unacknowledged open occurrences, and observed
  acknowledgment delay. Tabs separate history, repeated activity, and measurements
  around a selected trigger.
- **Response time and loss:** filter by site, device, and inclusive UTC dates.
  Set response-time and loss thresholds. Review counts, unweighted mean response,
  and nearest-rank p95 of known exported response averages. Recorded points are
  the default; optional lines are only visual guides.
- **Ask a question → Guided offline demo:** run 21 supplied reference queries or
  inspect four unsupported examples. These are reviewed SQL, not model output.
- **Explore data:** browse the additional operational tables and their schema.

The demo contains 12 occurrences across three alert definitions and 1,171 network
records. The snapshot anchor is **2026-11-08 00:00:00 UTC**. Three occurrences are
open; two are open without acknowledgment. Six acknowledged occurrences have a
mean observed delay of 7.83 minutes. Two network records have unknown response
time. Three exceed 100 ms; four exceed 5% packet loss. The p95 exported response
average is 24 ms. These authored patterns illustrate investigations, not real
monitoring behavior or measured model accuracy.

## Meaning of the calculations

An occurrence is one trigger lifecycle, not an email, note, or notification action.
`acknowledged_at` is the observed acknowledgment timestamp for a supported simple
lifecycle. Acknowledgment does not clear the occurrence. `cleared_at` records an
alert reset or explicit clear, not a proven device recovery. Open means no clear
was exported, under the contract that the relevant lifecycle export is complete.
All open ages use `snapshot_context.snapshot_at`, never the computer's clock.

Acknowledgment means exclude unacknowledged occurrences. Open ages and clearance
durations describe alerts, not outage durations. Short clearances and repeated
triggers can motivate investigation; they do not prove flapping or a root cause.
The UI's filters apply to all summary and ranking queries. Date filters select
occurrences by trigger time; their lifecycle state still reflects the snapshot
anchor, rather than reconstructing their state on the selected dates.

Network values are recorded interval averages. `response_ms` is milliseconds and
may be null. Null is unknown, not zero latency, and is excluded from response
means and p95. A record with 100% packet loss must have null response time.
Averages and percentiles are unweighted across exported rows; packet counts and
interval durations are not available. These are monitoring response measurements,
not application HTTP latency, per-packet percentiles, or SLA calculations.

The selected-trigger window is two hours before through one hour after its trigger,
inclusive. CPU/memory join only at matching device IDs and exact timestamps. A
missing match remains unknown. Co-occurrence is temporal association, not causation.

## Optional normalized tables

Older three-table snapshots continue to work. The new tables are optional; absent
capabilities show an unavailable message rather than fabricated zero totals.
An operational snapshot needs exactly one context row, and alert tables must be
provided as a pair. Empty tables can represent an explicitly exported empty set.
CPU history can be empty for a network-only export; devices and sites are required.

| Table | Required fields |
| --- | --- |
| snapshot_context | snapshot_at |
| network_metrics | device_id, collected_at, response_ms, packet_loss_pct |
| alert_definitions | id, name, severity |
| alert_occurrences | id, alert_id, device_id, triggered_at, acknowledged_at, cleared_at |

Times use UTC `YYYY-MM-DD HH:MM:SS`. Operational and CPU history may not extend
past the snapshot timestamp. IDs are positive SQLite-compatible integers. Imported
references, duplicate IDs/samples, loss ranges, finite measurements, and lifecycle
ordering are validated. Alerts use `info`, `notice`, `warning`, `serious`, or
`critical` severity labels. Both nullable lifecycle fields must be explicitly present.

## Orion export bundle

The bundle is one JSON object with these keys:

```text
snapshot_at            timezone-qualified ISO 8601 export anchor
nodes                  Orion.Nodes results with Site and DeviceType aliases
cpu_history            Orion.CPULoad results (may be empty)
network_history        Orion.ResponseTime results
alert_configurations   Orion.AlertConfigurations results
alert_objects          node-scoped Orion.AlertObjects results with NodeID alias
alert_history          Orion.AlertHistory results for complete simple occurrences
```

The optional top-level boolean `simulated` flag records authored provenance.
Bundled samples set it to true, and importing cannot accidentally downgrade that
flag by leaving the UI checkbox clear.

Every query result is a `{"results": [...]}` object. Network rows need NodeID,
DateTime, AvgResponseTime (explicit null allowed), and PercentLoss. Alert definition
rows need AlertID, Name, and documented Severity codes. Object rows need
AlertObjectID, AlertID, NodeID, and EntityType=`Orion.Nodes`. NodeID here is an
explicit export alias; it is not assumed to be a built-in AlertObjects field.
History rows need AlertHistoryID, AlertActiveID, AlertObjectID, EventType, and
TimeStamp. Orion timestamp values must be normalized to timezone-qualified ISO
8601 before import.

The adapter maps documented severity codes, groups simple history by AlertActiveID,
orders events by timestamp and history ID, and distinguishes trigger, acknowledgment,
reset, and manual-clear events. Notes and action events do not become trigger
occurrences. Incomplete triggers, duplicate history IDs, unacknowledgment histories,
multiple acknowledgments, and non-node/cumulative objects are rejected rather than
collapsed into misleading states. A richer entity/event model is needed for those
cases. Completeness of export pages and omitted clear events cannot be proven from
the supplied files; the exporter must supply complete relevant history.

Official references: [Orion alert entities and event/severity codes](https://solarwinds.github.io/OrionSDK/docs/alerts/)
and [Orion.ResponseTime fields](https://solarwinds.github.io/OrionSDK/schema/Orion.ResponseTime.html).

In the app, choose Import data → SolarWinds operational bundle. A downloadable
simulated sample is available there. Mark simulated files as simulated. Importing
makes no model calls and does not anonymize data. Terminal equivalent:

```sh
docker compose run --build --rm -v /absolute/path/bundle.json:/import/bundle.json:ro lab python -m network_sql.adapters.orion_operations /import/bundle.json data/operations.db --simulated
```

Use a new destination filename. No live API access or write-back verbs exist in
this adapter. Installed-schema compatibility, real exports, and live credentials
remain unverified.

## Offline verification

```sh
docker compose run --build --rm lab python -m tools.verify_operations
```

This creates a temporary demo, verifies 21 supplied SQL answers, and saves
`data/operations-reference.json` for Evaluation results. The four unsupported
questions are untested in this mode. Reference success is not model accuracy.

For a longer offline service check:

```sh
docker compose run --rm lab python -m tools.soak --duration 1200 --operational --report data/operations-soak.json
```

## Limits

No exact outage minutes, monthly availability/SLA compliance, delivered email
counts, or root causes are inferred. Alert severities reflect the exported
configuration; historical changes to definitions are not versioned. Table and
chart displays are capped at 100 rows with warnings. Summary and ranking metrics
use all matching rows; p95 may require sorting the filtered records. This is a
local prototype, not a production operations or incident-management system.
