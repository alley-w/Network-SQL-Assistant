"""Measure generated SQL results against our small reference set."""
import argparse
import hashlib
import json
import os
import tempfile
import time
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from network_sql.database import seed
from network_sql.llm import build_messages, generate_sql
from network_sql.executor import execute_query
from network_sql.dates import ClarificationRequired
from network_sql.repair import CorrectableQueryError, correction_prompt
from network_sql.source import read_only_connection, validate_schema
from network_sql.evaluation_io import validate_cases, write_report


def _messages(path, case):
    with closing(read_only_connection(path)) as db:
        return build_messages(db, case["question"], case.get("reference_date"))


def _check_clarification(path, case):
    """Exercise the application's date guard without falling back to a model refusal."""
    started = time.monotonic()
    result = {"id": case["id"], "question": case["question"],
              "expected_status": "clarification", "decision_source": "application"}
    try:
        _messages(path, case)
    except ClarificationRequired as error:
        result.update(status="pass", clarification=str(error))
    else:
        result["status"] = "missed_clarification"
    result["latency_seconds"] = round(time.monotonic() - started, 3)
    print(f"{result['status'].upper()} {case['id']} (application clarification)", flush=True)
    return result


def _attempt(path, case, messages, generate):
    """Request and score one answer. Return its fields and any error that allows a correction."""
    try:
        sql = generate(messages)
    except ValueError as error:
        return {"status": "generation_error", "error": str(error)}, None
    fields = {"generated_sql": sql}
    unsupported = case.get("expected_status") == "unsupported"
    if sql.strip() == "UNSUPPORTED":
        return {**fields, "status": "pass" if unsupported else "wrong_abstention"}, None
    try:
        actual = execute_query(path, sql)
    except ValueError as error:
        return {**fields, "status": "wrong_abstention" if unsupported else "execution_error", "error": str(error)}, (
            error if isinstance(error, CorrectableQueryError) else None)
    if unsupported:
        return {**fields, "status": "wrong_abstention"}, None
    matched = not actual["truncated"] and actual["rows"] == case["expected_rows"]
    return {**fields, "actual_rows": actual["rows"], "truncated": actual["truncated"],
            "status": "pass" if matched else "wrong_result"}, None


def evaluate_cases(path, cases, generate=None, *, repair=False):
    validate_cases(cases)
    generate = generate if generate is not None else generate_sql
    results = []
    calls = 0
    for case in cases:
        started = time.monotonic()
        expected = case.get("expected_status", "rows")
        if expected == "clarification":
            results.append(_check_clarification(path, case))
            continue
        result = {"id": case["id"], "question": case["question"], "expected_status": expected}
        if expected == "rows":
            result["expected_rows"] = case["expected_rows"]
        try:
            messages = _messages(path, case)
        except ClarificationRequired as error:
            result.update(status="pass" if expected == "unsupported" else "wrong_abstention",
                          decision_source="application", clarification=str(error),
                          latency_seconds=round(time.monotonic() - started, 3))
            results.append(result)
            print(f"{result['status'].upper()} {case['id']} (application clarification)", flush=True)
            continue
        result["decision_source"] = "model"
        result["prompt_sha256"] = hashlib.sha256(json.dumps(messages, sort_keys=True).encode()).hexdigest()
        outcome, correctable = _attempt(path, case, messages, generate)
        calls += 1
        if repair and correctable is not None:
            result["first_attempt"] = outcome
            outcome, _ = _attempt(path, case, correction_prompt(messages, outcome["generated_sql"], correctable), generate)
            calls += 1
        result.update(outcome)
        result["latency_seconds"] = round(time.monotonic() - started, 3)
        results.append(result)
        print(f"{result['status'].upper()} {case['id']} ({result['latency_seconds']}s)", flush=True)
    report = {**_summarize(results), "model_calls": calls}
    if repair:
        report["first_attempt_passed"] = sum(r.get("first_attempt", r)["status"] == "pass" for r in results)
    return report


def _summarize(results):
    passed = sum(result["status"] == "pass" for result in results)
    categories = {}
    kinds = ["rows", "unsupported"]
    if any(r["expected_status"] == "clarification" for r in results):
        kinds.append("clarification")
    for expected in kinds:
        group = [r for r in results if r["expected_status"] == expected]
        categories[expected] = {"total": len(group), "passed": sum(r["status"] == "pass" for r in group)}
    return {"total": len(results), "passed": passed, "categories": categories,
            "statuses": dict(Counter(r["status"] for r in results)),
            "accuracy": passed / len(results) if results else 0, "results": results}


def evaluate_reference_cases(path, cases):
    """Run supplied SQL directly and check the date guard only for explicit clarifications."""
    validate_cases(cases)
    results = []
    for case in cases:
        if case.get('expected_status') == 'clarification':
            results.append(_check_clarification(path, case))
            continue
        if case.get('expected_status') == 'unsupported' or 'sql' not in case:
            raise ValueError('Reference execution requires answerable cases with SQL.')
        started = time.monotonic()
        result = {'id': case['id'], 'question': case['question'],
                  'expected_status': 'rows', 'expected_rows': case['expected_rows'],
                  'reference_sql': case['sql'], 'decision_source': 'reference_sql'}
        try:
            actual = execute_query(path, case['sql'])
            result.update(actual_rows=actual['rows'], truncated=actual['truncated'],
                          status='pass' if not actual['truncated'] and actual['rows'] == case['expected_rows'] else 'wrong_result')
        except ValueError as error:
            result.update(status='execution_error', error=str(error))
        result['latency_seconds'] = round(time.monotonic()-started, 3)
        results.append(result)
        print(f"{result['status'].upper()} {case['id']} (reference SQL)", flush=True)
    return _summarize(results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", default="data/model-evaluation.json")
    parser.add_argument("--cases", default=str(Path(__file__).parent / "fixtures" / "examples.json"))
    parser.add_argument("--database", help="Existing normalized snapshot; opened read-only")
    parser.add_argument("--reference-only", action="store_true", help="Check reference SQL and explicit application clarifications without model calls")
    parser.add_argument("--repair", action="store_true", help="Allow one correction request after a column or table error")
    args = parser.parse_args()
    if args.repair and args.reference_only:
        parser.error("--repair needs model generation and conflicts with --reference-only")
    cases_file = Path(args.cases)
    try:
        cases = validate_cases(json.loads(cases_file.read_text()))
    except (OSError, ValueError) as error:
        parser.error(str(error))
    if not args.reference_only and not all(os.environ.get(key, "").strip() for key in ("LLM_BASE_URL", "LLM_MODEL")):
        parser.error("Configure LLM_BASE_URL and LLM_MODEL in .env first")
    skipped = 0
    unsupported_skipped = 0
    missing_sql = 0
    selected = cases
    if args.reference_only:
        selected = [case for case in cases if case.get("expected_status") == "clarification"
                    or ("sql" in case and case.get("expected_status", "rows") == "rows")]
        skipped = len(cases) - len(selected)
        unsupported_skipped = sum(case.get("expected_status") == "unsupported" for case in cases)
        missing_sql = skipped - unsupported_skipped
        if not selected:
            parser.error("No reference SQL or application clarification cases are available")
        clarifications = sum(c.get("expected_status") == "clarification" for c in selected)
        detail = f" and {clarifications} application clarification cases" if clarifications else ""
        print(f"Checking {len(selected) - clarifications} reference SQL queries{detail}; "
              f"{unsupported_skipped} unsupported cases and {missing_sql} cases without reference SQL are not tested. No model calls.")
    else:
        print(f"Evaluating {len(cases)} questions; at most {2 if args.repair else 1} model request(s) per question.", flush=True)
    database_hash = None
    def run(path):
        nonlocal database_hash
        database_hash = hashlib.sha256(Path(path).read_bytes()).hexdigest()
        if args.reference_only:
            return evaluate_reference_cases(path, selected)
        return evaluate_cases(path, selected, repair=args.repair)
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
    report.update(evaluation_mode=mode, unsupported_cases_not_tested=unsupported_skipped, reference_cases_missing_sql=missing_sql, database_sha256=database_hash,
                  database_source="explicit_snapshot" if args.database else "synthetic_demo")
    report.update(created_at=datetime.now(timezone.utc).isoformat(),
                  model=None if args.reference_only else os.environ["LLM_MODEL"],
                  dataset_sha256=hashlib.sha256(cases_file.read_bytes()).hexdigest(),
                  cases_file=cases_file.name,
                  scope=("Offline verification of reference SQL and any explicit application clarification cases; no model behavior measured." if args.reference_only else "Development-question evaluation on a selected dataset; not production accuracy."))
    destination = Path(args.report)
    write_report(destination, report)
    if args.repair:
        print(f"\nFirst attempt: {report['first_attempt_passed']}/{report['total']} correct.")
    print(f"\n{report['passed']}/{report['total']} correct ({report['accuracy']:.0%}). Report: {destination}")
    return 0 if report["passed"] == report["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
