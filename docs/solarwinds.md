# SolarWinds Orion: offline adapter and demo

The current adapter consumes exported query-response JSON. It has no live SWIS
client, credentials, or network connection. Bundled responses are authored
simulations, not work data or captures from a real Orion installation.

## Try it in the browser

Select **SolarWinds Orion demo** for free guided reference questions or
**SolarWinds Orion week demo** for a larger overview. Both datasets are prepared
locally on demand. The small demo's expected answers are kept separate from the
larger illustrative dataset.

To test an export, open Import data, choose SolarWinds Orion responses, select
inventory and CPU/memory history files, identify simulated data when applicable,
and click Import snapshot. The selected dataset changes only in that session.

## Export contract

Each file is an object containing a nonempty `results` array.

| Orion export field | Normalized field | Interpretation |
| --- | --- | --- |
| Inventory `NodeID` | devices.id | Preserved positive node identifier |
| Inventory `Caption` | devices.hostname | Display caption; unique in this prototype |
| Inventory alias `Site` | sites.name | Explicit deployment-specific grouping |
| Inventory alias `DeviceType` | devices.device_type | Explicit device classification |
| History `NodeID` | device_metrics.device_id | Reference to inventory |
| History `DateTime` | collected_at | Timezone-qualified ISO 8601, converted to UTC |
| History `AvgLoad` | cpu_pct | Recorded average CPU percentage |
| History `AvgPercentMemoryUsed` | memory_pct | Recorded average memory percentage |

The fields are based on the official [Orion.Nodes schema](https://solarwinds.github.io/OrionSDK/schema/Orion.Nodes.html)
and [Orion.CPULoad schema](https://solarwinds.github.io/OrionSDK/schema/Orion.CPULoad.html).
`Site` and `DeviceType` are our aliases, not assumed standard Orion fields. Map
verified custom properties or an explicit export mapping; SNMP Location is not
automatically treated as an organizational site.

Timestamps need an explicit timezone and whole-second precision. Normalize raw
SWIS timestamp serialization deliberately before import. The adapter rejects
naive dates, fractional seconds, null metrics, invalid percentages, duplicate
node/time pairs, and history that references unknown nodes. It does not fill in
missing values or infer a device type from a machine description.

Supply complete, bounded results at one consistent aggregation tier. Paging,
archive selection, installed schema differences, and the actual work deployment's
custom properties remain to be verified. The adapter cannot detect missing export
pages or reconstruct missing records.

## Terminal import

```sh
docker compose run --build --rm lab python -m network_sql.adapters.solarwinds network_sql/fixtures/orion_nodes_simulated.json network_sql/fixtures/orion_history_simulated.json data/orion-example.db --simulated
```

Choose a new output filename for every import. To use that file in terminal
commands or as the configured browser option, set
`NETWORK_DB_PATH=data/orion-example.db` in `.env` and restart Compose. Leave it blank
to use the original synthetic SQL lab by default.

## Offline reference checks

A one-command check creates a temporary demo, verifies the adapter and supplied
SQL, and saves the viewer report:

```sh
docker compose run --build --rm lab python -m tools.verify_orion
```

To check a particular imported snapshot instead:

```sh
docker compose run --rm lab python evaluate_model.py --database data/orion-example.db --cases network_sql/fixtures/orion_cases.json --reference-only --report data/orion-reference.json
```

This verifies 16 supplied SQL queries and explicitly leaves four unsupported
questions untested. It measures no model accuracy and makes no API requests.
The report appears under Evaluation results.

Removing `--reference-only` requests a real model evaluation and may incur
provider charges. Use a distinct report filename such as
`data/orion-model-evaluation.json` to keep it separate from reference verification.

## Semantic limits

Orion history values used here are averages. Threshold counts refer to exported
records, not incidents or outage minutes. True instantaneous peaks and activity
between records cannot be reconstructed. Interval durations and archive provenance
are not represented in the current shared metric model; reliable duration or
weighted-average analysis requires extending that model first.

All live compatibility and real-data answer accuracy remain unverified.
