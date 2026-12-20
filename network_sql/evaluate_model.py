"""Measure generated SQL results against our small reference set."""
import argparse
import hashlib
import json
import os
import sqlite3
import tempfile
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from network_sql.database import seed
from network_sql.llm import build_messages, generate_sql
from network_sql.executor import execute_query
from network_sql.dates import ClarificationRequired
from network_sql.source import validate_schema


def evaluate_cases(path, cases, generate=generate_sql):
    results = []
    for case in cases:
        started = time.monotonic()
        expected = case.get("expected_status", "rows")
        if expected not in {"rows", "unsupported", "clarification"}:
            raise ValueError(f"Unknown expected_status for {case['id']}: {expected}")
        result = {"id": case["id"], "question": case["question"], "expected_status": expected}
        if expected == "rows":
            result["expected_rows"] = case["expected_rows"]
        try:
            with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)) as db:
                messages = build_messages(db, case["question"], case.get("reference_date"))
        except ClarificationRequired as error:
            result.update(status="pass" if expected in {"unsupported", "clarification"} else "wrong_abstention",
                          decision_source="application", clarification=str(error),
                          latency_seconds=round(time.monotonic() - started, 3))
            results.append(result)
            print(f"{result['status'].upper()} {case['id']} (application clarification)", flush=True)
            continue
        if expected == "clarification":
            # A missing application guard is a failure even if a model would refuse.
            result.update(status="missed_clarification", decision_source="application",
                          latency_seconds=round(time.monotonic() - started, 3))
            results.append(result)
            print(f"MISSED_CLARIFICATION {case['id']}", flush=True)
            continue
        result["decision_source"] = "model"
        result["prompt_sha256"] = hashlib.sha256(json.dumps(messages, sort_keys=True).encode()).hexdigest()
        try:
            sql = generate(messages)
            result["generated_sql"] = sql
        except ValueError as error:
            result.update(status="generation_error", error=str(error))
        else:
            if expected == "unsupported" or sql.strip() == "UNSUPPORTED":
                result["status"] = "pass" if expected == "unsupported" and sql.strip() == "UNSUPPORTED" else "wrong_abstention"
                result["latency_seconds"] = round(time.monotonic() - started, 3)
                results.append(result)
                print(f"{result['status'].upper()} {case['id']} ({result['latency_seconds']}s)", flush=True)
                continue
            try:
                actual = execute_query(path, sql)
                result["actual_rows"] = actual["rows"]
                result["truncated"] = actual["truncated"]
                result["status"] = "pass" if not actual["truncated"] and actual["rows"] == case["expected_rows"] else "wrong_result"
            except ValueError as error:
                result.update(status="execution_error", error=str(error))
        result["latency_seconds"] = round(time.monotonic() - started, 3)
        results.append(result)
        print(f"{result['status'].upper()} {case['id']} ({result['latency_seconds']}s)", flush=True)
    passed = sum(result["status"] == "pass" for result in results)
    categories = {}
    kinds = ["rows", "unsupported"]
    if any(r["expected_status"] == "clarification" for r in results):
        kinds.append("clarification")
    for expected in kinds:
        group = [r for r in results if r["expected_status"] == expected]
        categories[expected] = {"total": len(group), "passed": sum(r["status"] == "pass" for r in group)}
    return {"total": len(results), "passed": passed, "categories": categories,
            "accuracy": passed / len(results) if results else 0, "results": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", default="data/model-evaluation.json")
    parser.add_argument("--cases", default=str(Path(__file__).parent / "fixtures" / "examples.json"))
    parser.add_argument("--database", help="Existing normalized snapshot; opened read-only")
    parser.add_argument("--reference-only", action="store_true", help="Check reference SQL and explicit application clarifications without model calls")
    args = parser.parse_args()
    cases_file = Path(args.cases)
    cases = json.loads(cases_file.read_text())
    if not cases:
        parser.error("Reference set is empty")
    if not args.reference_only and not all(os.environ.get(key, "").strip() for key in ("LLM_BASE_URL", "LLM_MODEL")):
        parser.error("Configure LLM_BASE_URL and LLM_MODEL in .env first")
    skipped = 0
    selected = cases
    if args.reference_only:
        selected = [case for case in cases if case.get("expected_status") == "clarification"
                    or ("sql" in case and case.get("expected_status", "rows") == "rows")]
        skipped = len(cases) - len(selected)
        if not selected:
            parser.error("No reference SQL or application clarification cases are available")
        clarifications = sum(c.get("expected_status") == "clarification" for c in selected)
        detail = f" and {clarifications} application clarification cases" if clarifications else ""
        print(f"Checking {len(selected) - clarifications} reference SQL queries{detail}; "
              f"{skipped} cases are not tested. No model calls.")
    else:
        print(f"Evaluating {len(cases)} questions; at most one model request per question.", flush=True)
    def run(path):
        if args.reference_only:
            responses = iter(case["sql"] for case in selected if case.get("expected_status", "rows") == "rows")
            return evaluate_cases(path, selected, generate=lambda messages: next(responses))
        return evaluate_cases(path, selected)
    if args.database:
        path = Path(args.database)
        if not path.is_file():
            parser.error("Snapshot database does not exist")
        validate_schema(path)
        report = run(path)
    else:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "evaluation.db"
            seed(path)
            report = run(path)
    mode = "reference_sql" if args.reference_only else "model"
    if args.reference_only:
        for result in report["results"]:
            if result["decision_source"] == "model":
                result["decision_source"] = "reference_sql"
    report.update(evaluation_mode=mode, unsupported_cases_not_tested=skipped,
                  database_source="explicit_snapshot" if args.database else "synthetic_demo")
    report.update(created_at=datetime.now(timezone.utc).isoformat(),
                  model=None if args.reference_only else os.environ["LLM_MODEL"],
                  dataset_sha256=hashlib.sha256(cases_file.read_bytes()).hexdigest(),
                  cases_file=cases_file.name,
                  scope=("Offline verification of reference SQL and any explicit application clarification cases; no model behavior measured." if args.reference_only else "Development-question evaluation on a selected dataset; not production accuracy."))
    destination = Path(args.report)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(report, indent=2) + "\n")
    print(f"\n{report['passed']}/{report['total']} correct ({report['accuracy']:.0%}). Report: {destination}")
    return 0 if report["passed"] == report["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
