"""Measure complete reference-table coverage on Spider's public validation split."""
from collections import defaultdict
import json

import pyarrow.parquet as pq
import sqlglot
from sqlglot import exp

from network_sql.assets import DATA
from network_sql.catalog import Table, retrieve

# Each strategy uses only the question, physical identifiers and declared relationships.
MODES = ("full", "ranked", "graph", "lexical", "semantic", "hybrid", "hybrid-graph")


def spider_catalog(record):
    columns = record["column_names_original"]
    names = record["table_names_original"]
    cols, links = defaultdict(list), defaultdict(list)
    for i, (table, col) in enumerate(columns):
        if table >= 0:
            cols[table].append((col, record["column_types"][i], int(i in record["primary_keys"])))
    for source, target in record["foreign_keys"]:
        t, col = columns[source]
        other, key = columns[target]
        links[t].append((col, names[other], key))
    return {name: Table(tuple(cols[i]), tuple(links[i])) for i, name in enumerate(names)}


def reference_tables(catalog, sql):
    lookup = {name.casefold(): name for name in catalog}
    tree = sqlglot.parse_one(sql, read="sqlite")
    aliases = {cte.alias.casefold() for cte in tree.find_all(exp.CTE)}
    tables = {lookup[t.name.casefold()] for t in tree.find_all(exp.Table) if t.name.casefold() not in aliases}
    if not tables:
        raise ValueError("Expected at least one reference table")
    return tables


def evaluate(catalogs, examples):
    scores = {mode: {"complete": 0, "tables": 0, "multi_complete": 0} for mode in MODES}
    by_db = {}
    multi = 0
    for example in examples:
        db = example["db_id"]
        catalog = catalogs[db]
        counts = by_db.setdefault(db, {"questions": 0, **dict.fromkeys(MODES, 0)})
        counts["questions"] += 1
        gold = reference_tables(catalog, example["query"])
        multi += len(gold) > 1
        for mode, stats in scores.items():
            selected = retrieve(catalog, example["question"], mode)
            complete = gold.issubset(selected)
            stats["complete"] += complete
            stats["tables"] += len(selected)
            stats["multi_complete"] += complete and len(gold) > 1
            counts[mode] += complete
    return {"dataset": "Spider validation", "questions": len(examples), "multi_table": multi,
            "databases": len(by_db), "k": 3, "scores": scores, "complete_by_database": by_db}


if __name__ == "__main__":
    folder = DATA / "spider"
    schemas = json.loads((folder / "schema.json").read_text())
    catalogs = {s["db_id"]: spider_catalog(s) for s in schemas}
    rows = pq.read_table(folder / "validation.parquet", columns=["db_id", "question", "query"]).to_pylist()
    report = evaluate(catalogs, rows)
    path = DATA / "spider-retrieval.json"
    path.write_text(json.dumps(report, indent=2) + "\n")
    print(report["questions"], "questions,", report["databases"], "databases,", report["multi_table"], "multi-table")
    for key, stats in report["scores"].items():
        print(key, stats)
    print("Report saved to", path)
