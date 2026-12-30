"""Small, deterministic execution check. This is not the official Spider scorer."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import tempfile
import time
import zipfile

import pyarrow.parquet as pq
import sqlglot

from network_sql.assets import DATA
from network_sql.llm import generate_sql
from network_sql.repair import CorrectableQueryError, correction_prompt
from network_sql.workspace import open_workspace

ARCHIVE_SHA = "00636695dabed6b5f4b8328a16b13e069a2f16591d5efcce57660669c85b121b"


def matches(expected, result, ordered):
    if result["truncated"] or len(result["columns"]) != len(expected["columns"]):
        return False
    if ordered:
        return expected["rows"] == result["rows"]
    return Counter(map(tuple, expected["rows"])) == Counter(map(tuple, result["rows"]))


def score(source, example, expected, mode, repair, generate=generate_sql):
    messages, tables = source.prompt(example["question"], mode=mode)
    ordered = bool(sqlglot.parse_one(example["query"], read="sqlite").args.get("order"))
    attempts = []
    for index in range(1 + int(repair)):
        start = time.monotonic()
        try:
            sql = generate(messages)
        except ValueError:
            attempts.append({"status": "generation_error"})
            break
        attempt = {"sql": sql, "model_seconds": round(time.monotonic() - start, 3)}
        attempts.append(attempt)
        if sql.strip() == "UNSUPPORTED":
            attempt["status"] = "abstained"
            break
        try:
            result = source.execute(sql, tables)
        except CorrectableQueryError as error:
            attempt["status"] = "correctable_error"
            if index == 0 and repair:
                messages = correction_prompt(messages, sql, error)
                continue
        except ValueError:
            attempt["status"] = "execution_error"
        else:
            attempt["status"] = "match" if matches(expected, result, ordered) else "wrong_result"
        break
    return {"tables": tables, "attempts": attempts}


def run(archive, count, mode, repair):
    with archive.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != ARCHIVE_SHA:
            raise ValueError("Expected the documented Spider database archive.")
    if os.getenv("ASSISTANT_TABLES") or os.getenv("ASSISTANT_GLOSSARY"):
        raise ValueError("Unset custom table filters and glossaries for the Spider evaluation.")
    if mode == "hybrid-graph":
        from network_sql.semantic import model
        model()
    rows = pq.read_table(DATA / "spider/validation.parquet", columns=["db_id", "question", "query"])
    grouped = defaultdict(list)
    for idx, example in enumerate(rows.to_pylist()):
        grouped[example["db_id"]].append((idx, example))
    results = []
    rng = random.Random(42)
    with zipfile.ZipFile(archive) as zipfile_obj, tempfile.TemporaryDirectory() as directory:
        for db, cases in sorted(grouped.items()):
            target = Path(directory) / "sample.db"
            with zipfile_obj.open(f"spider_data/database/{db}/{db}.sqlite") as src, target.open("wb") as dest:
                shutil.copyfileobj(src, dest)
            source = open_workspace("sqlite", sqlite_path=target)
            rng.shuffle(cases)
            chosen = 0
            for idx, example in cases:
                try:
                    expected = source.execute(example["query"])
                except ValueError:
                    continue
                if not expected["rows"] or expected["truncated"]:
                    continue
                outcome = score(source, example, expected, mode, repair)
                results.append({"database": db, "validation_index": idx, **outcome})
                print(db, idx, [a["status"] for a in outcome["attempts"]], flush=True)
                chosen += 1
                if chosen == count:
                    break
            if chosen != count:
                raise ValueError(f"Insufficient eligible questions for {db}.")
    return {"model": os.environ["LLM_MODEL"], "mode": mode, "repair": repair, "seed": 42,
            "per_database": count, "questions": len(results),
            "initial_matches": sum(r["attempts"][0]["status"] == "match" for r in results),
            "final_matches": sum(r["attempts"][-1]["status"] == "match" for r in results),
            "calls": sum(len(r["attempts"]) for r in results), "results": results}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--per-database", type=int, choices=range(1, 11), default=2)
    parser.add_argument("--mode", choices=["graph", "full", "hybrid-graph"], default="hybrid-graph")
    parser.add_argument("--repair", action="store_true")
    args = parser.parse_args()
    if not all(os.getenv(k) for k in ("LLM_MODEL", "LLM_BASE_URL")):
        parser.error("Configure the model provider before running the SQL benchmark.")
    report = run(args.archive, args.per_database, args.mode, args.repair)
    (DATA / "spider-execution.json").write_text(json.dumps(report, indent=2) + "\n")
    print({k: v for k, v in report.items() if k != "results"})
