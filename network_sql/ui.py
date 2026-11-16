"""Local browser interface; generation and execution are separate actions."""
import sqlite3
from contextlib import closing
from pathlib import Path

import pandas as pd
import streamlit as st

from network_sql.workspace import current_database, current_caption, dataset_options, selected_dataset, ORION, OPERATIONS
from network_sql.dates import resolve_question
from network_sql.llm import build_messages, generate_sql
from network_sql.executor import execute_query
from network_sql.generation_cache import get_or_generate
from network_sql.exports import csv_text
from network_sql.tables import column_labels
from network_sql.source import read_only_connection


def clear_answer():
    for key in ("answer", "result", "generation_error", "execution_error"):
        st.session_state.pop(key, None)


def change_dataset():
    clear_answer()
    st.session_state.pop("generation_cache", None)
    st.session_state.pop("demo_result", None)
    for key in list(st.session_state):
        if key.startswith(('overview_', 'ops_', 'quality_')) or key in {'question_mode', 'demo_question'}:
            st.session_state.pop(key, None)


def ask_question():
    path = current_database()
    st.title("Ask a question")
    st.write("Ask about network performance. Review the SQL, then explore the results.")
    st.caption(current_caption())

    if selected_dataset() in {ORION,OPERATIONS}:
        mode = st.radio("Question mode", ["Guided offline demo", "Ask a model"], key="question_mode", on_change=clear_answer)
        if mode == "Guided offline demo":
            from network_sql.demo import guided_demo
            guided_demo(path,operational=selected_dataset()==OPERATIONS)
            return

    st.text_area("Monitoring question", key="question", on_change=clear_answer,
                 placeholder="Which devices recorded CPU above 80%, and how many samples did each have?")
    st.date_input("Reference date (UTC, optional)", value=None, key="reference_date", on_change=clear_answer,
                  help="Required for today, yesterday, or tomorrow. This sets the date those words refer to.")
    st.caption("Example: with reference date November 4, ‘yesterday’ means November 3 UTC.")
    fresh = st.checkbox("Request a fresh model answer", value=False, key="fresh_answer",
                        help="By default, identical requests reuse SQL from this browser session. A fresh request may incur provider charges.")
    st.caption("Model generation may incur provider charges. Running SQL and downloading results do not call the model.")
    if st.button("Generate SQL", type="primary"):
        clear_answer()
        question = st.session_state.question.strip()
        reference = st.session_state.reference_date
        reference = reference.isoformat() if reference else None
        if not question:
            st.session_state.generation_error = "Enter a monitoring question first."
        else:
            try:
                resolved = resolve_question(question, reference)
                with closing(read_only_connection(path)) as db:
                    messages = build_messages(db, question, reference)
                with st.spinner("Generating SQL…"):
                    cache = st.session_state.setdefault("generation_cache", {})
                    sql, reused = get_or_generate(messages, cache, generate_sql, fresh=fresh)
                st.session_state.answer = {"question": question, "resolved_question": resolved, "sql": sql, "reused": reused}
            except ValueError as error:
                st.session_state.generation_error = str(error)

    if "generation_error" in st.session_state:
        st.warning(st.session_state.generation_error)
    answer = st.session_state.get("answer")
    if answer is None:
        st.info("Ask about the recorded tables: devices, metrics, and any imported alerts or network-quality records.")
        return
    if answer.get("reused"):
        st.caption("Reused SQL from this session. No new model request was made.")
    st.subheader("Review SQL")
    st.write(answer["resolved_question"])
    if answer["sql"].strip() == "UNSUPPORTED":
        st.info("This question needs data or context that is not available. Try a question supported by the tables in Explore data.")
        return
    st.code(answer["sql"], language="sql")
    st.caption("Model-generated SQL can answer the wrong question. Review the tables, filters, and date range.")
    if st.button("Run query"):
        st.session_state.pop("result", None)
        st.session_state.pop("execution_error", None)
        try:
            st.session_state.result = execute_query(path, answer["sql"])
        except ValueError as error:
            st.session_state.execution_error = str(error)
    if "execution_error" in st.session_state:
        st.error(st.session_state.execution_error)
    result = st.session_state.get("result")
    if result is not None:
        st.subheader("Results")
        if not result["rows"]:
            st.info("No matching records. Check the date range and filters; an empty result does not imply an outage.")
        else:
            st.dataframe(pd.DataFrame(result["rows"], columns=column_labels(result["columns"])), hide_index=True)
            st.caption(f"{len(result['rows'])} row(s) returned")
            st.download_button("Download CSV", csv_text(result), "network-results.csv", "text/csv")
        if result["truncated"]:
            st.warning("Showing the first 100 rows. Narrow the question for more focused results.")


def render_view(view):
    try:
        view()
    except (ValueError,sqlite3.Error,OSError) as error:
        st.error(f"Could not analyze this snapshot: {error}")


def main():
    from network_sql.views import explore_data, evaluation_results
    from network_sql.dashboard import overview
    from network_sql.import_view import import_data
    from network_sql.operations_view import alert_analysis, network_quality

    st.set_page_config(page_title="Network SQL Assistant", page_icon="📡", layout="wide")
    with st.sidebar:
        options = dataset_options()
        default = options.index(selected_dataset()) if selected_dataset() in options else 0
        st.selectbox("Dataset", options, index=default, key="dataset", on_change=change_dataset)
    try:
        current_database()
    except (ValueError, sqlite3.Error) as error:
        st.error(str(error))
        st.stop()
    # Retain question widgets when their page is temporarily absent.
    for key in list(st.session_state):
        if key in {"question", "reference_date", "question_mode", "demo_question"} or key.startswith(('overview_', 'ops_', 'quality_')):
            st.session_state[key] = st.session_state[key]
    with st.sidebar:
        st.header("Network SQL Assistant")
        st.caption(current_caption())
    page = st.navigation({
        "Workspace": [
            st.Page(overview, title="Monitoring overview", icon="📈", url_path="overview"),
            st.Page(ask_question, title="Ask a question", icon="💬", default=True),
        ],
        "Investigate": [
            st.Page(alert_analysis,title="Alert analysis",icon="🚨",url_path="alerts"),
            st.Page(network_quality,title="Response time and loss",icon="📡",url_path="network-quality"),
        ],
        "Data": [
            st.Page(explore_data, title="Explore data", icon="🗃️", url_path="data"),
            st.Page(import_data, title="Import data", icon="📥", url_path="import"),
        ],
        "Quality": [
            st.Page(evaluation_results, title="Evaluation results", icon="📊", url_path="evaluations"),
        ],
    })
    render_view(page.run)


if __name__ == "__main__":
    main()
