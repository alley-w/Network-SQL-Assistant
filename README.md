# Network SQL Assistant

Ask questions about network monitoring data, an Olist e-commerce snapshot or your own SQLite, PostgreSQL, MySQL or SQL Server tables. You can also generate SQL from MySQL and SQL Server schema exports without connecting to a server. The Streamlit app and CLI share schema discovery, SQL generation and restricted execution. Network monitoring remains the default, including SolarWinds Orion snapshot support.

## Choose a database

| Source | How to enable it | How questions become SQL |
| --- | --- | --- |
| Network monitoring | Default demo or `NETWORK_DB_PATH` | Configured model with network metric definitions and UTC rules |
| Olist | Import the Kaggle ZIP below | Local QueryLens classifier or configured model |
| Custom SQLite | Set `ASSISTANT_SQLITE_PATH` or use CLI `--sqlite FILE` | Configured model with discovered tables, columns and join keys |
| MySQL 8 | Set `ASSISTANT_MYSQL_DSN` | Live discovery and execution in one database with `mysql-live` |
| SQL Server | Set `ASSISTANT_TSQL_ODBC` and optionally `ASSISTANT_TSQL_SCHEMA` | Live discovery and execution in one schema with `tsql-live` |
| MySQL export | Set `ASSISTANT_MYSQL_DDL` or use `--source mysql --ddl FILE` | Schema-only generation with MySQL quoting |
| SQL Server export | Set `ASSISTANT_TSQL_DDL` or use `--source tsql --ddl FILE` | Schema-only generation with T-SQL syntax |
| PostgreSQL | Set `ASSISTANT_POSTGRES_DSN` and optionally `ASSISTANT_PG_SCHEMA` | Configured model with PostgreSQL syntax and a single reporting schema |

Run `docker compose up --build -d web`, open [the workspace](http://localhost:8501) and choose **Database** in the sidebar. Explore the schema, generate SQL, review the retrieved tables and joins, then run the query. Results include CSV export and a chart when there is one unique label column and one numeric measure. Changing databases clears prior SQL, results and follow-up context.

### Connect an existing database

Copy `.env.example` to `.env` and configure the existing OpenAI-compatible model settings. Docker mounts the ignored `sources/` directory read-only at `/sources`. Place an offline SQLite snapshot in that directory and set `ASSISTANT_SQLITE_PATH=/sources/shop.db`. Keep `NETWORK_DB_PATH` for normalized network snapshots only.

For PostgreSQL, use a dedicated non-owner reporting login with CONNECT, schema USAGE and SELECT only on intended tables. Use the server's TLS options and configure the DSN only on the server. A typical configuration looks like this.

```dotenv
ASSISTANT_POSTGRES_DSN=postgresql://report_reader@db.example.com:5432/analytics?sslmode=verify-full
ASSISTANT_PG_SCHEMA=reporting
```

For MySQL 8, use a dedicated account with direct SELECT grants on the intended tables. The adapter rejects other grants and role assignments. Percent-encode the username and password in the URL. Outside localhost, PyMySQL requires TLS with certificate and hostname verification. Set `ASSISTANT_MYSQL_CA` for a private certificate authority.

```dotenv
ASSISTANT_MYSQL_DSN=mysql://report_reader:REPLACE_ME@db.example.com:3306/analytics
ASSISTANT_MYSQL_CA=/sources/mysql-ca.pem
```

For SQL Server, grant a dedicated user SELECT only on intended tables in one schema. The adapter checks for owner, writer and table modification rights. SQL Server relies on the permissions you grant. Configure encryption and certificate verification in the ODBC driver. This example requires Microsoft ODBC Driver 18 installed on the machine running Python.

```dotenv
ASSISTANT_TSQL_ODBC='Driver={ODBC Driver 18 for SQL Server};Server=tcp:db.example.com,1433;Database=analytics;UID=report_reader;PWD=REPLACE_ME;Encrypt=yes;TrustServerCertificate=no'
ASSISTANT_TSQL_SCHEMA=reporting
```

The Docker image includes unixODBC and FreeTDS. For that driver, use a FreeTDS connection string and configure its trusted CA and hostname checks before connecting remotely. You can list installed drivers with `docker compose run --rm lab python -c "import pyodbc; print(pyodbc.drivers())"`. CI uses Microsoft ODBC with Windows LocalDB. Remote TLS and FreeTDS connections require separate verification in your environment.

Keep credentials in your local environment and never commit them. Restart the web service after changing settings. The optional `ASSISTANT_TABLES` setting is a comma-separated list of exact table names. It applies to all custom sources, so use matching configurations or separate deployments when their allowlists differ. Blank includes all readable application tables in the selected source. For live sources, the explorer shows rows locally. The provider receives the question and the selected schema, including names and types. Credentials and row samples are excluded from the generated prompt.

Use `--preview` to inspect a prompt without contacting a model. Live sources still connect to the database for metadata. The CLI executes generated SQL only with `--execute`.

```sh
docker compose run --rm lab python generate.py --sqlite /sources/shop.db --preview "Total orders by customer city"
docker compose run --rm lab python generate.py --source mysql-live --preview "Which products had the most orders?"
docker compose run --rm lab python generate.py --source tsql-live --preview "Which sites have the most devices?"
docker compose run --rm lab python generate.py --source postgres --retrieval graph "Which regions have the highest receipts?"
```

### Import MySQL or SQL Server definitions

For SQL review without a live connection, put a UTF-8 file of CREATE TABLE statements in `sources/`. Use one namespace per file and include the primary and foreign keys inline or as table constraints. SQL Server GO batch separators are supported. Omit inserts, ALTER statements and other commands. The importer reads table names, column names, types and keys without executing the file. It drops defaults and comments. The file size limit is 2 MB.

Set `ASSISTANT_MYSQL_DDL=/sources/shop.sql` or `ASSISTANT_TSQL_DDL=/sources/reporting.sql` in `.env`, then restart the web service with `docker compose up --build -d web`. Use **Explore data** to inspect the schema and **Download SQL** to save a proposed query. Review the query under the corresponding database's default schema. These sources have no execution route. Try a model-free preview from the CLI.

```sh
docker compose run --rm lab python generate.py --source mysql --ddl /sources/shop.sql --preview "How many orders per customer?"
docker compose run --rm lab python generate.py --source tsql --ddl /sources/reporting.sql --preview "Which five sites have the most devices?"
```

### Find relevant tables and define metrics

The default CLI mode `graph` ranks up to three keyword matches and follows foreign keys to connect them. Use `ranked` for keywords alone and `full` for the full permitted catalog. A small schema or zero keyword matches can use all tables. The prompt has a 48,000-character budget for custom sources. Queries can access only the selected tables.

Install [Potion Base 8M](https://huggingface.co/minishlab/potion-base-8M) once to enable local semantic retrieval. The shared Docker volume keeps its weights across restarts.

```sh
docker compose run --build --rm lab python -m network_sql.assets embeddings
docker compose run --rm lab python generate.py --sqlite /sources/shop.db --retrieval hybrid-graph --preview "Revenue by city"
```

With embeddings installed, the web app defaults to **Hybrid + graph** on sources that use schema retrieval. `semantic` selects the three most similar tables. `hybrid` averages embedding cosine similarity and normalized BM25. `hybrid-graph` also adds intermediate tables. Retrieval runs locally. Generation sends the question, selected schema and any matching definitions to the configured model. The original network and offline Olist workflows retain their own prompts or planner.

For company-specific metrics, set `ASSISTANT_GLOSSARY=/sources/glossary.json`. Each key is a source type such as `sqlite`, `postgres`, `mysql-live`, `tsql-live`, `mysql`, `tsql` or `olist`. Use trusted definitions for the active database only. For example, a shop with an invoices table might use the following file.

```json
{
  "sqlite": [
    {
      "terms": ["gross sales", "GMV"],
      "tables": ["invoices"],
      "definition": "Sum invoices.subtotal for paid invoices only. Exclude shipping and taxes."
    }
  ]
}
```

A case-insensitive phrase match includes the definition and its required tables. If a required table is outside the permitted catalog, generation stops. Definitions cannot grant access.

For eligible SQL errors, the browser offers **Suggest corrected SQL**. It sends the same prompt, previous SQL and a short diagnostic to the provider. For SQLite sources the diagnostic names the table that owns a misplaced column and its join keys, using only the schema already selected for that question. It never includes result rows or the raw database error. Review the correction before clicking **Run query** again. The CLI equivalent is `--execute --repair`, which can make one additional model call and runs the correction under the same access limits. Failed permissions, timeouts and unsupported requests do not trigger retry. Successful execution still requires checking the business meaning.

### Benchmark results

On [1,034 Spider validation questions](benchmarks/README.md), hybrid retrieval with graph traversal selected every required table 1,014 times. In a separate paired sample of 40 eligible questions, Qwen2.5-Coder 0.5B matched 21 reference results and 1.5B matched 23. Median model time increased from 2.58 to 5.15 seconds. A correction attempt added no matches for either model. Open **Evaluation results** to compare generated queries or read the [reproduction instructions](benchmarks/README.md).

A [revised network prompt](benchmarks/README.md#network-prompt-revision) was compared with the original on 63 held-out monitoring questions. First attempts improved from 30 to 39 with a local 3B model and from 45 to 48 with a 7B model. One correction request raised those to 47 and 51. The 7B model did slightly worse on alert and network-quality questions, so keep reviewing generated SQL.

**Scope.** Custom sources support ordinary tables in a single database or schema. Views, arbitrary functions, cross-database joins and other engines need additional support. Server adapters validate SQL, qualify tables, limit query time and return up to 100 rows. PostgreSQL and MySQL use read-only transactions. Use database permissions and trusted reporting schemas as the access boundary. The web app is for local use and has no authentication.

### Try QueryLens without an API key

Download the [Brazilian E-Commerce Public Dataset by Olist](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) as `sources/olist.zip`. The database and original ZIP stay outside Git. The adapted snapshot is covered by [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/).

```sh
docker compose run --build --rm lab python querylens/prepare.py /sources/olist.zip
docker compose run --rm lab python generate.py --source olist --offline --execute "Monthly revenue in 2017"
docker compose run --rm lab node querylens/evaluate.mjs --save
```

The import creates `data/olist.db` in the shared volume and refuses to overwrite an existing snapshot. It selects 96,470 delivered orders through August 2018, remaps IDs, translates categories and averages reviews per order. Revenue excludes freight. Refresh the app and select **Olist · QueryLens**. Try “Monthly revenue in 2017” followed by “What about 2018?” The offline model is specific to Olist. Its ten metrics and limited grammar do not transfer to arbitrary databases.

The original QueryLens planner uses a TF-IDF classifier, latent semantic indexing, BM25, graph traversal and metric catalog repair. Its SQL goes through the same restricted SQLite executor as the other sources. The comparison is available under **Evaluation results** after saving a report. The 80 development prompts represent 40 reference queries in two phrasings. These results measure the local Olist pipeline only. To retrain the included model, use Python 3.12 with scikit-learn 1.8.0 and run `python querylens/train.py`. The offline planner requires Node 24, included in Docker.

### Test the database adapters

`python -m unittest discover -v` runs the offline tests with the installed requirements. For an optional disposable PostgreSQL integration test on a supported Linux host, install `pgserver==0.1.4` and run `TEST_EMBEDDED_POSTGRES=1 python -m unittest tests.test_postgres -v`. This test provisions its own reporting role and never uses an existing database. The Olist integration check runs when its local snapshot exists.

GitHub Actions provisions disposable MySQL and SQL Server LocalDB databases and runs the same four reporting tests against each. These cover discovery and joins, CLI review and execution with a stubbed model, row limits, invalid columns and rejection of unauthorized queries. The fixtures never use application credentials.

SQLBot is an architectural reference. The application contains no copied SQLBot code.

## Try the free demo

With Docker Desktop running:

```sh
docker compose up --build -d web
```

Open [localhost:8501](http://localhost:8501).

1. Choose **Network monitoring** under **Database**, then select **SolarWinds Orion demo** under **Dataset**.
2. Open **Ask a question** and keep **Guided offline demo** selected.
3. Choose a question, review its reference SQL, and run it.
4. Select **SolarWinds operations demo** for alert history, acknowledgment, response
   time, and packet-loss investigations. See [the operational guide](docs/operations.md).
5. Select **SolarWinds Orion week demo** and open **Monitoring overview** for
   a longer series with CPU spikes and missing measurements.

These flows make **no model requests**. Reviewed demo SQL is explicitly labeled;
it is not presented as AI-generated output.

## Workspace

The monitoring overview, investigations and snapshot imports appear when **Network monitoring** is selected. Other databases share the question, exploration and evaluation pages.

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
result rows. For network monitoring the prompt also lists join keys, what the
selected snapshot does not record, and a few authored example queries. These come
from table definitions, never from your records. Keys stay in the server
environment. Never commit `.env`.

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

## Round two evaluation

The [round two suite](network_sql/fixtures/evaluation_round2.json) adds 18 cases on the
default synthetic dataset. It preserves the original challenge baseline.

Run the offline check to verify 12 reference queries and two date clarifications.
The queries cover UTC boundaries, distinct devices, strict thresholds, and the
difference between a count of zero and an empty result. The four requests for
unavailable data require a model and are skipped offline.

```sh
docker compose run --build --rm lab python evaluate_model.py --cases network_sql/fixtures/evaluation_round2.json --reference-only --report data/round2-reference.json
```

To evaluate all 18 cases with a configured model, use the following command.
It may make up to 16 billable requests. The application handles the two date
clarifications before contacting the model.

```sh
docker compose run --build --rm lab python evaluate_model.py --cases network_sql/fixtures/evaluation_round2.json --report data/round2-model.json
```

Add `--repair` to allow one correction request after a column or table error. The
report then keeps the first-attempt score, the corrected score and the number of
model calls separate. This can add up to one billable request per question.

The [development suite](network_sql/fixtures/development_cases.json) has 21 questions
for trying prompt changes on the operations demo snapshot. Tune against it rather than
the round two, Orion or operations suites, which are more useful as final checks.

Open **Evaluation results** to view either report, compare results by category,
and filter for failures. Only the live run measures model behavior.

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
