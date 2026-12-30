"""Local browser interface; generation and execution are separate actions."""
import sqlite3

import pandas as pd
import streamlit as st

from network_sql.workspace import network_workspace, open_workspace, options
from network_sql.catalog import describe
from network_sql.llm import generate_sql
from network_sql.repair import CorrectableQueryError, correction_prompt
from network_sql.semantic import installed
from network_sql.datasets import current_database, current_caption, dataset_options, selected_dataset, ORION, OPERATIONS
from network_sql.generation_cache import get_or_generate
from network_sql.exports import csv_text
from network_sql.tables import column_labels


def clear_answer():
    for key in ("answer", "result", "generation_error", "execution_error", "repair_error"):
        st.session_state.pop(key, None)


def change_dataset():
    clear_answer()
    st.session_state.pop("generation_cache", None)
    st.session_state.pop("demo_result", None)
    for key in list(st.session_state):
        if key.startswith(('overview_', 'ops_', 'quality_')) or key in {'question_mode', 'demo_question'}:
            st.session_state.pop(key, None)


def change_source():
    change_dataset()
    for key in ("question", "reference_date", "prior_intent", "retrieval", "offline", "fresh_answer"):
        st.session_state.pop(key, None)


def ask_question(source):
    network = source.kind == "network"
    st.title("Ask a question")
    st.write("Generate SQL from exported table definitions. Execution is unavailable for this source."
             if source.review_only else "Review the generated SQL before running it against the selected database.")
    st.caption(source.caption)
    if network and selected_dataset() in {ORION, OPERATIONS}:
        question_mode = st.radio("Question mode", ["Guided offline demo", "Ask a model"], key="question_mode", on_change=clear_answer)
        if question_mode == "Guided offline demo":
            from network_sql.demo import guided_demo
            guided_demo(source.path, operational=selected_dataset() == OPERATIONS)
            return

    offline = source.kind == "olist" and st.checkbox(
        "QueryLens offline model", value=True, key="offline", on_change=clear_answer,
        help="Uses the local Olist classifier. Try monthly revenue in 2017, then What about 2018?")
    mode = "graph"
    if not network and not offline:
        modes = ["graph", "ranked", "full"]
        if installed():
            modes = ["hybrid-graph", "hybrid", "semantic", *modes]
        labels = {"graph": "Keyword + graph", "ranked": "Keyword", "full": "Full schema",
                  "semantic": "Semantic", "hybrid": "Hybrid", "hybrid-graph": "Hybrid + graph"}
        mode = st.selectbox("Schema retrieval", modes, key="retrieval", format_func=labels.get,
                            on_change=clear_answer, help="Hybrid combines keyword and local embedding scores. Graph adds tables needed to join matches.")
        st.caption("Generation sends the question, schema and matching glossary definitions to your configured model.")
    hint = ("Which devices recorded CPU above 80%?" if network else
            "Show monthly revenue in 2017" if source.kind == "olist" else
            "Ask about the tables shown in Explore data")

    st.text_area("Monitoring question" if network else "Question", key="question", on_change=clear_answer,
                 placeholder=hint, max_chars=2000)
    if not offline:
        st.date_input("Reference date (UTC, optional)", value=None, key="reference_date", on_change=clear_answer,
                      help="Required for today, yesterday, or tomorrow. This sets the date those words refer to.")
        st.caption("Example: with reference date November 4, ‘yesterday’ means November 3 UTC.")
        fresh = st.checkbox("Request a fresh model answer", value=False, key="fresh_answer",
                            help="Identical requests reuse SQL from this browser session by default.")
        st.caption("Model generation may incur provider charges. Running SQL and downloading results do not call the model.")
    if st.button("Generate SQL", type="primary"):
        clear_answer()
        question = st.session_state.question.strip()
        reference = st.session_state.get("reference_date") if not offline else None
        reference = reference.isoformat() if reference else None
        if not question:
            st.session_state.generation_error = "Enter a question first."
        else:
            try:
                if offline:
                    plan = source.offline(question, st.session_state.get("prior_intent"))
                    st.session_state.prior_intent = plan["intent"]
                    answer = {**plan, "resolved_question": question}
                else:
                    messages, tables = source.prompt(question, reference, mode)
                    with st.spinner("Generating SQL…"):
                        cache = st.session_state.setdefault("generation_cache", {})
                        sql, reused = get_or_generate(messages, cache, generate_sql, fresh=fresh)
                    answer = {"resolved_question": messages[-1]["content"], "sql": sql, "tables": tables, "messages": messages, "reused": reused}
                st.session_state.answer = answer
            except (ValueError, sqlite3.Error) as error:
                st.session_state.generation_error = str(error)

    if "generation_error" in st.session_state:
        st.warning(st.session_state.generation_error)
    answer = st.session_state.get("answer")
    if answer is None:
        st.info(hint)
        return
    if answer.get("reused"):
        st.caption("Reused SQL from this session. No new model request was made.")
    st.subheader("Review SQL")
    st.write(answer["resolved_question"])
    if answer["sql"].strip() == "UNSUPPORTED":
        st.info("This question needs data or context that is not available. Check Explore data for available columns.")
        return
    if "original_sql" in answer:
        st.info("This is a proposed correction. Review it before running.")
        with st.expander("Original SQL"):
            st.code(answer["original_sql"], language="sql")
    st.code(answer["sql"], language="sql")
    if answer.get("description"):
        st.caption(answer["description"])
    with st.expander("Retrieved schema and join keys"):
        st.code(describe(source.catalog, answer["tables"], source.dialect), language="text")
        if "messages" in answer:
            st.caption("Model instructions and definitions")
            st.text(answer["messages"][0]["content"].split("Schema:\n")[0])
            shown = answer["messages"][1:-1]
            if shown:
                st.text("Example questions sent with this request:\n\n" + "\n".join(m["content"] for m in shown))
    st.caption("Model-generated SQL can answer the wrong question. Review the tables, filters, and date range.")
    if source.review_only:
        st.download_button("Download SQL", answer["sql"], "query.sql", "text/plain")
        return
    if st.button("Run query"):
        st.session_state.pop("result", None)
        st.session_state.pop("execution_error", None)
        st.session_state.pop("repair_error", None)
        try:
            st.session_state.result = source.execute(answer["sql"], answer["tables"])
        except CorrectableQueryError as error:
            st.session_state.execution_error = str(error)
            if "messages" in answer and "original_sql" not in answer:
                st.session_state.repair_error = error
        except (ValueError, sqlite3.Error) as error:
            st.session_state.execution_error = str(error)
    if "execution_error" in st.session_state:
        st.error(st.session_state.execution_error)
    if "repair_error" in st.session_state:
        if st.button("Suggest corrected SQL", help="Make one additional model request using the same schema."):
            error = st.session_state.pop("repair_error")
            try:
                messages = correction_prompt(answer["messages"], answer["sql"], error)
                with st.spinner("Checking the query against the same schema…"):
                    corrected = generate_sql(messages)
                st.session_state.answer = {**answer, "sql": corrected, "original_sql": answer["sql"]}
                st.session_state.pop("execution_error", None)
                st.rerun()
            except ValueError as error:
                st.warning(str(error))
    result = st.session_state.get("result")
    if result is not None:
        st.subheader("Results")
        if not result["rows"]:
            st.info("No matching records. Check the date range and filters; the selected filters may exclude all rows.")
        else:
            frame = pd.DataFrame(result["rows"], columns=column_labels(result["columns"]))
            st.dataframe(frame, hide_index=True)
            if len(frame) > 1 and len(frame.columns) == 2 and frame.columns.is_unique:
                values = pd.to_numeric(frame.iloc[:, 1], errors="coerce")
                if values.notna().all() and frame.iloc[:, 0].is_unique:
                    chart = pd.DataFrame({"group": frame.iloc[:, 0].astype(str), "value": values})
                    chart_fn = st.line_chart if frame.iloc[:, 0].astype(str).str.match(r"^\d{4}-").all() else st.bar_chart
                    chart_fn(chart, x="group", y="value")
            st.caption(f"{len(result['rows'])} row(s) returned")
            st.download_button("Download CSV", csv_text(result), "network-results.csv", "text/csv")
        if result["truncated"]:
            st.warning("Showing the first 100 rows. Narrow the question for more focused results.")


def render_view(view, *, network=True):
    try:
        view()
    except (ValueError, sqlite3.Error, OSError) as error:
        subject = "snapshot" if network else "source"
        st.error(f"Could not analyze this {subject}: {error}")


def main():
    from network_sql.views import explore_data, evaluation_results
    from network_sql.dashboard import overview
    from network_sql.import_view import import_data
    from network_sql.operations_view import alert_analysis, network_quality

    st.set_page_config(page_title="Network SQL Assistant", page_icon="📡", layout="wide")
    # Preserve page-specific widgets across Streamlit navigation.
    for key in list(st.session_state):
        if key in {"question", "reference_date", "question_mode", "demo_question", "dataset",
                   "offline", "retrieval"} or key.startswith(("overview_", "ops_", "quality_")):
            st.session_state[key] = st.session_state[key]
    with st.sidebar:
        st.header("Network SQL Assistant")
        choices = options()
        kind = st.selectbox("Database", list(choices), format_func=choices.get,
                            key="active_database", on_change=change_source)
        try:
            if kind == "network":
                datasets = dataset_options()
                selected = selected_dataset()
                default = datasets.index(selected) if selected in datasets else 0
                st.selectbox("Dataset", datasets, index=default, key="dataset", on_change=change_dataset)
                path = current_database()
                source = network_workspace(path, current_caption(path))
            else:
                source = open_workspace(kind)
        except (ValueError, sqlite3.Error, OSError) as error:
            st.error(str(error))
            st.stop()
        st.caption(source.caption)

    def ask():
        ask_question(source)

    def explore():
        explore_data(source)

    pages = {
        "Workspace": [st.Page(ask, title="Ask a question", icon="💬", default=True)],
        "Data": [st.Page(explore, title="Explore data", icon="🗃️", url_path="data")],
        "Quality": [st.Page(evaluation_results, title="Evaluation results", icon="📊", url_path="evaluations")],
    }
    if kind == "network":
        pages["Workspace"].append(st.Page(overview, title="Monitoring overview", icon="📈", url_path="overview"))
        pages["Investigate"] = [
            st.Page(alert_analysis, title="Alert analysis", icon="🚨", url_path="alerts"),
            st.Page(network_quality, title="Response time and loss", icon="📡", url_path="network-quality"),
        ]
        pages["Data"].append(st.Page(import_data, title="Import data", icon="📥", url_path="import"))
    page = st.navigation(pages)
    render_view(page.run, network=kind == "network")


if __name__ == "__main__":
    main()
