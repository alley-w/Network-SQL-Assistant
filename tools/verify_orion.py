"""Verify the bundled Orion adapter and reference answers in one offline command."""
import argparse
import hashlib
import json
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from network_sql.adapters.solarwinds import import_orion
from network_sql.evaluate_model import evaluate_reference_cases
from network_sql.evaluation_io import validate_cases, write_report

FIXTURES = Path(__file__).resolve().parents[1] / 'network_sql' / 'fixtures'


def verify(destination):
    cases_path = FIXTURES/'orion_cases.json'
    cases = validate_cases(json.loads(cases_path.read_text()))
    answerable = [case for case in cases if case.get('expected_status') != 'unsupported' and 'sql' in case]
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory)/'orion.db'
        counts = import_orion(FIXTURES/'orion_nodes_simulated.json',FIXTURES/'orion_history_simulated.json',path,simulated=True)
        report = evaluate_reference_cases(path,answerable)
        report.update(database_sha256=hashlib.sha256(path.read_bytes()).hexdigest(), inventory_counts=counts)
    report.update(evaluation_mode='reference_sql',model=None,database_source='bundled_simulated_orion',
                  unsupported_cases_not_tested=sum(case.get('expected_status')=='unsupported' for case in cases),
                  reference_cases_missing_sql=sum(case.get('expected_status')!='unsupported' and 'sql' not in case for case in cases),
                  dataset_sha256=hashlib.sha256(cases_path.read_bytes()).hexdigest(),cases_file=cases_path.name,
                  created_at=datetime.now(timezone.utc).isoformat(),
                  scope='Offline adapter and reference SQL verification on authored simulated Orion data. No model accuracy, unsupported-request handling, or live Orion compatibility measured.')
    write_report(destination,report)
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report',type=Path,default=Path('data/orion-reference.json'))
    args=parser.parse_args()
    report=verify(args.report)
    print(f"{report['passed']}/{report['total']} Orion reference queries passed; {report['unsupported_cases_not_tested']} unsupported questions not tested. No model calls.")
    return 0 if report['passed']==report['total'] else 1


if __name__=='__main__':
    raise SystemExit(main())
