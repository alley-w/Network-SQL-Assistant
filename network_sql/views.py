"""Read-only data exploration and saved evaluation reports."""
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pandas as pd
import streamlit as st

from network_sql.executor import execute_query
from network_sql.workspace import current_database, current_caption
from network_sql.evaluation_io import load_report
from network_sql.source import read_only_connection, application_schema

ROOT = Path(__file__).resolve().parent.parent


def explore_data():
    path = current_database()
    st.title("Explore data")
    st.write("Each site has devices; each device has timestamped CPU and memory records.")
    st.caption(current_caption())
    counts = execute_query(path, "SELECT (SELECT COUNT(*) FROM sites), (SELECT COUNT(*) FROM devices), (SELECT COUNT(*) FROM device_metrics)")["rows"][0]
    for column, label, count in zip(st.columns(3), ("Sites", "Devices", "Samples"), counts):
        column.metric(label, count)
    st.info("A sample is a measurement, not an outage. Interface bandwidth and downtime are not recorded.")
    queries = {
        "sites": "SELECT * FROM sites ORDER BY id LIMIT 20",
        "devices": "SELECT * FROM devices ORDER BY id LIMIT 20",
        "device_metrics": "SELECT * FROM device_metrics ORDER BY collected_at, device_id LIMIT 20",
        "snapshot_context": "SELECT * FROM snapshot_context LIMIT 1",
        "network_metrics": "SELECT * FROM network_metrics ORDER BY collected_at, device_id LIMIT 20",
        "alert_definitions": "SELECT * FROM alert_definitions ORDER BY id LIMIT 20",
        "alert_occurrences": "SELECT * FROM alert_occurrences ORDER BY triggered_at, id LIMIT 20",
    }
    with closing(read_only_connection(path)) as db:
        present={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    table = st.selectbox("Table", [name for name in queries if name in present])
    result = execute_query(path, queries[table])
    st.dataframe(pd.DataFrame(result["rows"], columns=result["columns"]), hide_index=True)
    st.caption("Preview: up to 20 rows, ordered by identifier or timestamp.")
    with st.expander("Database schema"):
        with closing(read_only_connection(path)) as db:
            schema = application_schema(db)
        st.code(schema, language="sql")


def evaluation_results():
    st.title("Evaluation results")
    st.write("Inspect saved reports, including generated SQL and questions that failed.")
    st.caption("Viewing reports makes no model requests. Baselines are historical runs on small synthetic datasets.")
    st.caption("Saved reports describe the dataset used for that run. Changing the sidebar dataset does not rerun evaluation.")
    candidates = {
        "Development baseline": ROOT / "benchmarks" / "baseline.json",
        "Challenge baseline": ROOT / "benchmarks" / "challenge-baseline.json",
        "Latest development run": Path("data/model-evaluation.json"),
        "Latest challenge run": Path("data/challenge-evaluation.json"),
        "Operational reference checks": Path("data/operations-reference.json"),
        "Orion reference checks": Path("data/orion-reference.json"),
        "Orion model evaluation": Path("data/orion-model-evaluation.json"),
    }
    available = {label: path for label, path in candidates.items() if path.is_file()}
    if not available:
        st.info("No saved evaluation reports are available yet.")
        return
    selected = st.selectbox("Report", list(available))
    try:
        report = load_report(available[selected])
        results = report["results"]
        if not isinstance(results, list):
            raise ValueError("Invalid results")
        passed, total = report["passed"], report["total"]
    except (OSError, ValueError, KeyError, TypeError):
        st.warning("This report could not be read. Generate a new evaluation report and try again.")
        return
    st.caption("Evaluation mode: " + report.get("evaluation_mode", "historical model run"))
    st.metric("Questions passed", f"{passed}/{total}")
    model = report.get("model") or "No model used"
    st.caption(f"Model: {model} · Recorded: {report.get('created_at', 'unspecified')}")
    if report.get('evaluation_mode') == 'reference_sql':
        st.caption(f"Not tested: {report.get('unsupported_cases_not_tested', 0)} unsupported questions; {report.get('reference_cases_missing_sql', 0)} questions without reference SQL.")
    st.info(report.get("scope", "Results on a small synthetic dataset; not a production accuracy estimate."))
    failures_only = st.checkbox("Show failed questions only")
    visible = [r for r in results if not failures_only or r.get("status") != "pass"]
    if not visible:
        st.success("No failed questions in this report.")
    for result in visible:
        with st.expander(f"{result.get('status', 'unknown').upper()} · {result.get('question', result.get('id', 'Question'))}"):
            sql = result.get("generated_sql") or result.get("reference_sql")
            if sql:
                st.caption("Supplied reference SQL" if 'reference_sql' in result else "Model-generated SQL")
                st.code(sql, language="sql")
            st.json({key: value for key, value in result.items() if key not in {"generated_sql", "reference_sql"}})
