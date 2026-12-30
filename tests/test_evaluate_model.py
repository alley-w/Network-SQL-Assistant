import tempfile
import subprocess
import sys
import json
import unittest
from pathlib import Path
from unittest.mock import Mock

from network_sql.database import seed
from network_sql.evaluate_model import evaluate_cases
from network_sql.evaluation_io import load_report, write_report


class EvaluationTests(unittest.TestCase):
    def test_challenge_reference_answers(self):
        from network_sql.executor import execute_query
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "db"
            seed(path)
            for case in json.loads((Path(__file__).resolve().parents[1] / "network_sql" / "fixtures" / "challenge_cases.json").read_text()):
                if "sql" in case:
                    with self.subTest(case=case["id"]):
                        self.assertEqual(execute_query(path, case["sql"])["rows"], case["expected_rows"])

    def test_abstention_scoring(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "db"
            seed(path)
            cases = [
                {"id": "missing", "question": "Downtime?", "expected_status": "unsupported"},
                {"id": "invented", "question": "Downtime?", "expected_status": "unsupported"},
                {"id": "answerable", "question": "Count devices", "expected_rows": [[6]]},
            ]
            responses = iter(["UNSUPPORTED", "SELECT 0", "UNSUPPORTED"])
            report = evaluate_cases(path, cases, lambda messages: next(responses))
            self.assertEqual([r["status"] for r in report["results"]], ["pass", "wrong_abstention", "wrong_abstention"])
            self.assertEqual(report["categories"]["unsupported"], {"total": 2, "passed": 1})

    def test_distinguishes_pass_wrong_and_execution_error(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "db"
            seed(path)
            cases = [{"id": str(i), "question": "How many devices?", "expected_rows": [[6]]} for i in range(4)]
            responses = iter(["SELECT COUNT(*) FROM devices", "SELECT 5", "DELETE FROM devices", "SELECT * FROM device_metrics"])
            report = evaluate_cases(path, cases, lambda messages: next(responses))
            self.assertEqual([r["status"] for r in report["results"]], ["pass", "wrong_result", "execution_error", "wrong_result"])
            self.assertEqual(report["accuracy"], 0.25)
            self.assertTrue(report["results"][3]["truncated"])

    def test_round_two_through_cli_without_model(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / "report.json"
            result = subprocess.run(
                [sys.executable, "evaluate_model.py", "--cases",
                 "network_sql/fixtures/evaluation_round2.json", "--reference-only",
                 "--report", str(destination)],
                cwd=root, capture_output=True, text=True, timeout=10,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            report = load_report(destination)
            self.assertEqual(report["reference_cases_missing_sql"], 0)
            self.assertTrue(report["database_sha256"])
            self.assertEqual(sum("reference_sql" in r for r in report["results"]), 12)
            self.assertFalse(any("generated_sql" in r for r in report["results"]))
            self.assertIsNone(report["model"])
            self.assertEqual(report["passed"], 14)
            self.assertEqual(report["total"], 14)
            self.assertEqual(report["unsupported_cases_not_tested"], 4)
            self.assertEqual(report["categories"]["rows"], {"total": 12, "passed": 12})
            self.assertEqual(report["categories"]["clarification"], {"total": 2, "passed": 2})
            sources = {row["decision_source"] for row in report["results"]}
            self.assertEqual(sources, {"reference_sql", "application"})

    def test_clarification_does_not_use_model_refusal_as_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "db"
            seed(path)
            model = Mock(side_effect=AssertionError("Application should never call the model here"))
            cases = [
                {"id": "needs_date", "question": "CPU yesterday?", "expected_status": "clarification"},
                {"id": "guard_missed", "question": "Count devices", "expected_status": "clarification"},
            ]
            report = evaluate_cases(path, cases, model)
            model.assert_not_called()
            destination = Path(directory) / "missed.json"
            write_report(destination, report)
            self.assertEqual(load_report(destination), report)
            self.assertEqual([row["status"] for row in report["results"]], ["pass", "missed_clarification"])
            self.assertEqual(report["categories"]["clarification"], {"total": 2, "passed": 1})

    def test_generation_failure_is_recorded(self):
        def fail(messages):
            raise ValueError("Model service returned HTTP 429")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "db"
            seed(path)
            report = evaluate_cases(path, [{"id": "count", "question": "Count devices", "expected_rows": [[6]]}], fail)
            self.assertEqual(report["results"][0]["status"], "generation_error")
            self.assertEqual(report["passed"], 0)


class ReferencePipelineTests(unittest.TestCase):
    def test_reference_sql_does_not_apply_model_date_clarification_or_shift_cases(self):
        from unittest.mock import patch
        from network_sql.evaluate_model import evaluate_reference_cases
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'demo.db'
            seed(path)
            cases = [
                {'id':'relative','question':'CPU yesterday?', 'sql':'SELECT 11','expected_rows':[[11]]},
                {'id':'next','question':'Count devices','sql':'SELECT COUNT(*) FROM devices','expected_rows':[[6]]},
            ]
            with patch('network_sql.evaluate_model.build_messages', side_effect=AssertionError('Reference SQL does not use prompts')), patch('network_sql.evaluate_model.generate_sql', side_effect=AssertionError('No model')):
                report = evaluate_reference_cases(path,cases)
            self.assertEqual(report['passed'],2)
            self.assertEqual([row['actual_rows'] for row in report['results']],[[[11]],[[6]]])
            self.assertTrue(all('generated_sql' not in row for row in report['results']))


if __name__ == "__main__":
    unittest.main()
