import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from network_sql.evaluation_io import validate_cases, load_report, write_report, validate_report


class EvaluationIOTests(unittest.TestCase):
    def report(self):
        return {'total': 1, 'passed': 1, 'accuracy': 1.0,
                'results': [{'question': 'Count devices', 'status': 'pass'}]}

    def test_invalid_cases_fail_before_generation(self):
        from network_sql.evaluate_model import evaluate_cases
        for cases in [None, [], [None], [{'id':'x'}], [{'id':'x','question':'Q','expected_rows':'bad'}], [{'id':'x','question':'Q','expected_status':'invented'}], [{'id':'x','question':'Q','expected_rows':[[1],[1,2]]}], [{'id':'x','question':'Q','reference_date':'2026-02-30','expected_rows':[]}], [{'id':'x','question':'Q','expected_rows':[[{'invalid':'cell'}]]}], [{'id':'x','question':'Q','expected_status':[]}], [{'id':'x','question':'Q','expected_rows':[]}, {'id':'x','question':'Q','expected_rows':[]}]]:
            with self.subTest(cases=cases), patch('network_sql.evaluate_model.generate_sql') as model:
                with self.assertRaises(ValueError):
                    evaluate_cases('missing.db', cases)
                model.assert_not_called()

    def test_corrupt_report_counters_and_rows_are_rejected(self):
        for key,value in [('total',True),('passed',2),('accuracy',float('nan')),('scope',{}),('results',[None])]:
            report = self.report()
            report[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_report(report)
        report = self.report()
        report['results'][0]['status'] = 'wrong_result'
        with self.assertRaises(ValueError):
            validate_report(report)

    def test_atomic_publish_round_trip_and_failed_write_preserves_report(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'report.json'
            write_report(path, self.report())
            self.assertEqual(load_report(path), self.report())
            original = path.read_bytes()
            with patch('network_sql.evaluation_io.os.replace', side_effect=OSError('simulated disk failure')):
                with self.assertRaises(OSError):
                    write_report(path, self.report())
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual([p.name for p in Path(directory).iterdir()], ['report.json'])

    def test_incomplete_json_does_not_render(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'report.json'
            path.write_text('{"total":')
            with self.assertRaises(ValueError):
                load_report(path)
