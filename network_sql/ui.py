"""Local browser interface; generation and execution are separate actions."""
import csv
import io
import sqlite3

import pandas as pd
import streamlit as st

from network_sql.workspace import open_workspace, options
from network_sql.catalog import describe
from network_sql.llm import generate_sql


def clear_answer():
    for key in ("answer", "result", "generation_error", "execution_error"):
        st.session_state.pop(key, None)


def change_source():
    clear_answer()
    for key in ("question", "reference_date", "prior_intent", "retrieval", "offline"):
        st.session_state.pop(key, None)


def ask_question(source):
    network = source.kind == "network"
    st.title("Ask a question")
    st.write("Review the generated SQL before running it against the selected database.")
    st.caption(source.caption)
    offline = source.kind == "olist" and st.checkbox(
        "QueryLens offline model", value=True, key="offline", on_change=clear_answer,
        help="Uses the local Olist classifier. Try monthly revenue in 2017, then What about 2018?")
    mode = "graph"
    if not network and not offline:
        mode = st.selectbox("Schema retrieval", ["graph", "ranked", "full"], key="retrieval",
                            on_change=clear_answer, help="Graph adds connecting tables to keyword matches. Full sends all permitted tables.")
        st.caption("Generation sends the question and selected schema to your configured model. Table rows stay local.")
    hint = ("Which devices recorded CPU above 80%?" if network else
            "Show monthly revenue in 2017" if source.kind == "olist" else
            "Ask about the tables shown in Explore data")

    st.text_area("Monitoring question" if network else "Question", key="question", on_change=clear_answer,
                 placeholder=hint, max_chars=2000)
    if not offline:
        st.date_input("Reference date (UTC, optional)", value=None, key="reference_date", on_change=clear_answer,
                      help="Required for today, yesterday, or tomorrow. This sets the date those words refer to.")
        st.caption("Example: with reference date November 4, ‘yesterday’ means November 3 UTC.")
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
                        sql = generate_sql(messages)
                    answer = {"resolved_question": messages[1]["content"], "sql": sql, "tables": tables}
                st.session_state.answer = answer
            except (ValueError, sqlite3.Error) as error:
                st.session_state.generation_error = str(error)

    if "generation_error" in st.session_state:
        st.warning(st.session_state.generation_error)
    answer = st.session_state.get("answer")
    if answer is None:
        st.info(hint)
        return
    st.subheader("Review SQL")
    st.write(answer["resolved_question"])
    if answer["sql"].strip() == "UNSUPPORTED":
        st.info("This question needs data or context that is not available. Check Explore data for available columns.")
        return
    st.code(answer["sql"], language="sql")
    if answer.get("description"):
        st.caption(answer["description"])
    with st.expander("Retrieved schema and join keys"):
        st.code(describe(source.catalog, answer["tables"]), language="text")
    st.caption("Model-generated SQL can answer the wrong question. Review the tables, filters, and date range.")
    if st.button("Run query"):
        st.session_state.pop("result", None)
        st.session_state.pop("execution_error", None)
        try:
            st.session_state.result = source.execute(answer["sql"], answer["tables"])
        except (ValueError, sqlite3.Error) as error:
            st.session_state.execution_error = str(error)
    if "execution_error" in st.session_state:
        st.error(st.session_state.execution_error)
    result = st.session_state.get("result")
    if result is not None:
        st.subheader("Results")
        if not result["rows"]:
            st.info("No matching records. Check the date range and filters; the selected filters may exclude all rows.")
        else:
            frame = pd.DataFrame(result["rows"], columns=result["columns"])
            st.dataframe(frame, hide_index=True)
            if len(frame) > 1 and len(frame.columns) == 2 and frame.columns.is_unique:
                values = pd.to_numeric(frame.iloc[:, 1], errors="coerce")
                if values.notna().all() and frame.iloc[:, 0].is_unique:
                    chart = pd.DataFrame({"group": frame.iloc[:, 0].astype(str), "value": values})
                    chart_fn = st.line_chart if frame.iloc[:, 0].astype(str).str.match(r"^\d{4}-").all() else st.bar_chart
                    chart_fn(chart, x="group", y="value")
            st.caption(f"{len(result['rows'])} row(s) returned")
            output = io.StringIO()
            writer = csv.writer(output)
            # Escape spreadsheet formula prefixes in exported text cells.
            def cell(value):
                return "'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")) else value
            writer.writerow([cell(value) for value in result["columns"]])
            writer.writerows([[cell(value) for value in row] for row in result["rows"]])
            st.download_button("Download CSV", output.getvalue(), "network-results.csv", "text/csv")
        if result["truncated"]:
            st.warning("Showing the first 100 rows. Narrow the question for more focused results.")


def main():
    from network_sql.views import explore_data, evaluation_results

    st.set_page_config(page_title="Network SQL Assistant", page_icon="📡", layout="wide")
    for key in ("question", "reference_date"):
        if key in st.session_state:
            st.session_state[key] = st.session_state[key]
    with st.sidebar:
        st.header("Network SQL Assistant")
        choices = options()
        kind = st.selectbox("Database", list(choices), format_func=choices.get,
                            key="active_database", on_change=change_source)
        try:
            source = open_workspace(kind)
        except (ValueError, sqlite3.Error, OSError) as error:
            st.error(str(error))
            st.stop()
        st.caption(source.caption)
    def ask():
        ask_question(source)

    def explore():
        explore_data(source)

    page = st.navigation([
        st.Page(ask, title="Ask a question", icon="💬", default=True),
        st.Page(explore, title="Explore data", icon="🗃️", url_path="data"),
        st.Page(evaluation_results, title="Evaluation results", icon="📊", url_path="evaluations"),
    ])
    page.run()


if __name__ == "__main__":
    main()
