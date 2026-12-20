"""Read-only data exploration and saved evaluation reports."""
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pandas as pd
import streamlit as st

from network_sql.executor import execute_query
from network_sql.catalog import describe, quote
from network_sql.source import database_path, dataset_caption

ROOT = Path(__file__).resolve().parent.parent


def explore_data(source=None):
    st.title("Explore data")
    if source and source.kind != "network":
        st.caption(source.caption)
        st.write("Choose a table to preview up to 20 rows. No model request is made.")
        table = st.selectbox("Table", list(source.catalog))
        st.code(describe(source.catalog, list(source.catalog)), language="text")
        try:
            result = source.execute(f"SELECT * FROM {quote(table)} LIMIT 20", [table])
            st.dataframe(pd.DataFrame(result["rows"], columns=result["columns"]), hide_index=True)
        except (ValueError, sqlite3.Error) as error:
            st.warning(str(error))
        return
    path = database_path()
    st.write("Each site has devices; each device has hourly CPU and memory samples.")
    st.caption(dataset_caption())
    counts = execute_query(path, "SELECT (SELECT COUNT(*) FROM sites), (SELECT COUNT(*) FROM devices), (SELECT COUNT(*) FROM device_metrics)")["rows"][0]
    for column, label, count in zip(st.columns(3), ("Sites", "Devices", "Samples"), counts):
        column.metric(label, count)
    st.info("A sample is a measurement, not an outage. Interface bandwidth and downtime are not recorded.")
    table = st.selectbox("Table", ["sites", "devices", "device_metrics"])
    queries = {
        "sites": "SELECT * FROM sites ORDER BY id LIMIT 20",
        "devices": "SELECT * FROM devices ORDER BY id LIMIT 20",
        "device_metrics": "SELECT * FROM device_metrics ORDER BY collected_at, device_id LIMIT 20",
    }
    result = execute_query(path, queries[table])
    st.dataframe(pd.DataFrame(result["rows"], columns=result["columns"]), hide_index=True)
    st.caption("Preview: up to 20 rows, ordered by identifier or timestamp.")
    with st.expander("Database schema"):
        with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as db:
            schema = "\n\n".join(row[0] + ";" for row in db.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' ORDER BY name"))
        st.code(schema, language="sql")


def evaluation_results():
    st.title("Evaluation results")
    st.write("Inspect saved reports, including generated SQL and questions that failed.")
    st.caption("Viewing reports makes no model requests. Baselines are historical runs on small synthetic datasets.")
    comparison = Path("data/querylens-evaluation.json")
    if comparison.is_file():
        if st.toggle("Show QueryLens Olist retrieval comparison"):
            try:
                data = json.loads(comparison.read_text())
                st.caption(f"{data['total']} development prompts. Two phrasings per reference query. Offline model only.")
                st.dataframe(pd.DataFrame(data["scores"])[["label", "complete", "correct"]], hide_index=True)
            except (OSError, ValueError, KeyError, TypeError):
                st.warning("Could not read the QueryLens report.")
    candidates = {
        "Development baseline": ROOT / "benchmarks" / "baseline.json",
        "Challenge baseline": ROOT / "benchmarks" / "challenge-baseline.json",
        "Latest development run": Path("data/model-evaluation.json"),
        "Latest challenge run": Path("data/challenge-evaluation.json"),
        "Orion reference checks": Path("data/orion-reference.json"),
        "Orion model evaluation": Path("data/orion-model-evaluation.json"),
    }
    available = {label: path for label, path in candidates.items() if path.is_file()}
    if not available:
        st.info("No saved evaluation reports are available yet.")
        return
    selected = st.selectbox("Report", list(available))
    try:
        report = json.loads(available[selected].read_text())
        results = report["results"]
        if not isinstance(results, list):
            raise ValueError("Invalid results")
        passed, total = report["passed"], report["total"]
    except (OSError, ValueError, KeyError, TypeError):
        st.warning("This report could not be read. Generate a new evaluation report and try again.")
        return
    st.caption("Evaluation mode: " + report.get("evaluation_mode", "historical model run"))
    st.metric("Questions passed", f"{passed}/{total}")
    st.caption(f"Model: {report.get('model', 'unspecified')} · Recorded: {report.get('created_at', 'unspecified')}")
    st.info(report.get("scope", "Results on a small synthetic dataset; not a production accuracy estimate."))
    failures_only = st.checkbox("Show failed questions only")
    visible = [r for r in results if not failures_only or r.get("status") != "pass"]
    if not visible:
        st.success("No failed questions in this report.")
    for result in visible:
        with st.expander(f"{result.get('status', 'unknown').upper()} · {result.get('question', result.get('id', 'Question'))}"):
            if result.get("generated_sql"):
                st.code(result["generated_sql"], language="sql")
            st.json({key: value for key, value in result.items() if key != "generated_sql"})
