"""Validate evaluation inputs and publish reports atomically."""
import json
from datetime import date
import math
import os
import tempfile
from pathlib import Path

STATUSES = {'pass', 'wrong_result', 'wrong_abstention', 'generation_error', 'execution_error', 'missed_clarification'}


def validate_cases(cases):
    if not isinstance(cases, list) or not cases:
        raise ValueError('Reference cases must be a nonempty array.')
    ids = set()
    for case in cases:
        if not isinstance(case, dict):
            raise ValueError('Each reference case must be an object.')
        identity, question = case.get('id'), case.get('question')
        if not isinstance(identity, str) or not identity.strip() or identity in ids:
            raise ValueError('Reference case IDs must be nonempty unique strings.')
        ids.add(identity)
        if not isinstance(question, str) or not question.strip():
            raise ValueError(f'Case {identity} needs a nonempty question.')
        expected = case.get('expected_status', 'rows')
        if not isinstance(expected, str) or expected not in {'rows', 'unsupported', 'clarification'}:
            raise ValueError(f'Case {identity} has an unsupported expected_status.')
        rows = []
        if expected == 'rows':
            rows = case.get('expected_rows')
            if not isinstance(rows, list) or not all(isinstance(row, list) for row in rows):
                raise ValueError(f'Case {identity} needs expected_rows as an array of arrays.')
            if rows and any(len(row) != len(rows[0]) for row in rows):
                raise ValueError(f'Case {identity} has inconsistent result column counts.')
        anchor = case.get('reference_date')
        if anchor is not None:
            try:
                if not isinstance(anchor, str) or date.fromisoformat(anchor).isoformat() != anchor:
                    raise ValueError
            except ValueError:
                raise ValueError(f'Case {identity} needs a valid YYYY-MM-DD reference date.') from None
        for row in rows:
            for value in row:
                if not isinstance(value, (str, int, float, bool, type(None))) or (type(value) is float and not math.isfinite(value)):
                    raise ValueError(f'Case {identity} has an unsupported expected cell value.')
        if 'sql' in case and (not isinstance(case['sql'], str) or not case['sql'].strip()):
            raise ValueError(f'Case {identity} needs nonempty SQL text.')
    return cases


def validate_report(report):
    if not isinstance(report, dict) or not isinstance(report.get('results'), list):
        raise ValueError('Report needs a results array.')
    total, passed = report.get('total'), report.get('passed')
    if type(total) is not int or type(passed) is not int or not 0 <= passed <= total or total != len(report['results']):
        raise ValueError('Report totals do not match its results.')
    for result in report['results']:
        if not isinstance(result, dict) or not isinstance(result.get('status'), str) or result.get('status') not in STATUSES:
            raise ValueError('Report contains an invalid result status.')
        if not isinstance(result.get('question'), str):
            raise ValueError('Report question must be text.')
        first = result.get('first_attempt', {'status': 'execution_error'})
        if not isinstance(first, dict) or first.get('status') not in STATUSES or not isinstance(first.get('generated_sql', ''), str):
            raise ValueError('Report contains an invalid first attempt.')
        for key in ('generated_sql', 'reference_sql'):
            if key in result and not isinstance(result[key], str):
                raise ValueError('Report SQL must be text.')
    if passed != sum(row['status'] == 'pass' for row in report['results']):
        raise ValueError('Report pass count does not match its results.')
    if 'accuracy' in report:
        accuracy = report['accuracy']
        if type(accuracy) not in (int, float) or not math.isfinite(accuracy) or not math.isclose(accuracy, passed / total if total else 0):
            raise ValueError('Report accuracy does not match its counts.')
    if 'first_attempt_passed' in report and report['first_attempt_passed'] != sum(
            row.get('first_attempt', row)['status'] == 'pass' for row in report['results']):
        raise ValueError('Report first-attempt count does not match its results.')
    for key in ('scope', 'created_at', 'evaluation_mode'):
        if key in report and not isinstance(report[key], str):
            raise ValueError(f'Report {key} must be text.')
    return report


def load_report(path):
    path = Path(path)
    if path.stat().st_size > 20_000_000:
        raise ValueError('Report is larger than the 20 MB viewer limit.')
    return validate_report(json.loads(path.read_text()))


def write_report(path, report):
    validate_report(report)
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=destination.parent, suffix='.json.tmp', delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(report, stream, indent=2, allow_nan=False)
            stream.write('\n')
        os.replace(temporary, destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
