"""Offline verification of operational monitoring questions and supplied SQL."""
import argparse
import hashlib
import json
import tempfile
from datetime import datetime,timezone
from pathlib import Path
from network_sql.operations_demo import create_snapshot
from network_sql.evaluate_model import evaluate_reference_cases
from network_sql.evaluation_io import validate_cases,write_report

CASES=Path(__file__).resolve().parents[1]/'network_sql'/'fixtures'/'operations_cases.json'


def verify(destination):
    cases=validate_cases(json.loads(CASES.read_text()))
    selected=[c for c in cases if 'sql' in c]
    with tempfile.TemporaryDirectory() as directory:
        path=Path(directory)/'operations.db'
        counts=create_snapshot(path)
        report=evaluate_reference_cases(path,selected)
        report.update(database_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),inventory_counts=counts)
    report.update(evaluation_mode='reference_sql',model=None,database_source='bundled_simulated_orion_operations',
                  unsupported_cases_not_tested=len(cases)-len(selected),reference_cases_missing_sql=0,
                  dataset_sha256=hashlib.sha256(CASES.read_bytes()).hexdigest(),cases_file=CASES.name,
                  created_at=datetime.now(timezone.utc).isoformat(),
                  scope='Authored simulated alert and response-time reference SQL checks. No model accuracy, causal analysis, or live Orion compatibility measured.')
    write_report(destination,report)
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report',type=Path,default=Path('data/operations-reference.json'))
    args=parser.parse_args()
    report=verify(args.report)
    print(f"{report['passed']}/{report['total']} operational reference queries passed. No model calls.")
    return 0 if report['passed']==report['total'] else 1


if __name__=='__main__':
    raise SystemExit(main())
