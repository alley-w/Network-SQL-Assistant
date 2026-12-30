"""Generate SQL for review against an explicitly selected database."""
import argparse
import json
import sqlite3
import sys

from network_sql.llm import generate_sql
from network_sql.repair import CorrectableQueryError, correction_prompt
from network_sql.workspace import open_workspace


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question")
    parser.add_argument("--preview", action="store_true", help="Print the prompt without contacting a model")
    parser.add_argument("--execute", action="store_true", help="Run SQL with enforced read-only access")
    parser.add_argument("--reference-date", help="UTC reference date in YYYY-MM-DD format")
    parser.add_argument("--source", choices=["network", "olist", "sqlite", "postgres", "mysql", "tsql", "mysql-live", "tsql-live"])
    parser.add_argument("--ddl", metavar="FILE", help="MySQL or SQL Server CREATE TABLE export for review only")
    parser.add_argument("--sqlite", metavar="FILE", help="Inspect a custom SQLite file in read-only mode")
    parser.add_argument("--retrieval", choices=["graph", "ranked", "full", "semantic", "hybrid", "hybrid-graph"], default="graph")
    parser.add_argument("--offline", action="store_true", help="Use the local QueryLens Olist classifier")
    parser.add_argument("--repair", action="store_true", help="Allow one model retry on a column or table error")
    args = parser.parse_args()
    if args.repair and (not args.execute or args.offline or args.preview):
        parser.error("--repair requires --execute with model generation")
    if not args.question.strip():
        parser.error("question must not be empty")
    if args.ddl and args.source not in ("mysql", "tsql"):
        parser.error("--ddl requires --source mysql or --source tsql")
    if args.source in ("mysql", "tsql") and args.execute:
        parser.error("Exported schemas support generation and preview only")
    if args.sqlite and args.source not in (None, "sqlite"):
        parser.error("--sqlite conflicts with the chosen source")
    if args.offline and args.preview:
        parser.error("offline generation uses no model prompt")
    kind = args.source or ("sqlite" if args.sqlite else "network")
    try:
        source = open_workspace(kind, sqlite_path=args.sqlite, ddl_path=args.ddl)
        if args.offline:
            plan = source.offline(args.question)
            sql, tables = plan["sql"], plan["tables"]
        else:
            messages, tables = source.prompt(args.question, args.reference_date, args.retrieval)
            if args.preview:
                print(json.dumps(messages, indent=2))
                return 0
            sql = generate_sql(messages)
        print("Generated SQL:\n" if args.execute else "For review only — not validated or executed:\n")
        print(sql)
        if args.execute:
            try:
                result = source.execute(sql, tables)
            except CorrectableQueryError as error:
                if not args.repair:
                    raise
                sql = generate_sql(correction_prompt(messages, sql, error))
                print("Corrected SQL:\n" + sql)
                result = source.execute(sql, tables)
            print(json.dumps(result, indent=2, default=str))
    except (ValueError, sqlite3.Error, OSError) as error:
        print(f"Query failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
