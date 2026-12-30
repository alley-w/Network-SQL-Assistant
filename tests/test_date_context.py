import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from network_sql.database import seed
from network_sql.dates import ClarificationRequired, resolve_question, utc_day_bounds
from network_sql.evaluate_model import evaluate_cases


class DateContextTests(unittest.TestCase):
    def test_missing_reference(self):
        for day in ["today", "Yesterday", "TOMORROW"]:
            with self.subTest(day=day), self.assertRaises(ClarificationRequired):
                resolve_question(f"CPU {day}?")

    def test_boundaries(self):
        self.assertEqual(resolve_question("CPU yesterday?", "2026-01-01"), "CPU on 2025-12-31 UTC?")
        self.assertEqual(resolve_question("CPU tomorrow?", "2024-02-28"), "CPU on 2024-02-29 UTC?")
        self.assertEqual(resolve_question("CPU today?", "2026-11-04"), "CPU on 2026-11-04 UTC?")

    def test_invalid_dates(self):
        for value in ["2026-02-30", "20261104", "2026-1-4", "bad"]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                resolve_question("CPU today", value)

    def test_other_relative_periods_need_explicit_range(self):
        for phrase in ["last week", "past 7 days", "3 days ago", "recently", "now"]:
            with self.subTest(phrase=phrase), self.assertRaises(ClarificationRequired):
                resolve_question(f"CPU {phrase}", "2026-11-04")

    def test_explicit_date_unchanged(self):
        self.assertEqual(resolve_question("CPU on November 3, 2026"), "CPU on November 3, 2026")

    def test_explicit_days_have_exact_bounds(self):
        expected = [("2026-11-03", "2026-11-03 00:00:00", "2026-11-04 00:00:00")]
        for text in ["on November 3, 2026 UTC?", "on Nov 3 2026", "on Nov. 3rd, 2026", "3 November 2026", "on 2026-11-03 UTC?",
                     "November 3, 2026 and 2026-11-03"]:
            with self.subTest(text=text):
                self.assertEqual(utc_day_bounds(text), expected)
        self.assertEqual(utc_day_bounds("2026-12-31")[0][2], "2027-01-01 00:00:00")
        self.assertEqual([day for day, *_ in utc_day_bounds("from 2026-11-02 through 2026-11-04")], ["2026-11-02", "2026-11-04"])

    def test_no_bounds_when_the_question_is_more_specific_or_incomplete(self):
        for text in ["Count devices", "November 3, 2026 at 23:00 UTC", "from November 2 to November 4, 2026", "February 30, 2026",
                     "in November 2026", "2026-13-01", "9999-12-31", "2026-11-03 at 5 pm", "samples 3 may 2026 devices or November 3"]:
            with self.subTest(text=text):
                self.assertEqual(utc_day_bounds(text), [])

    def test_clarification_skips_model(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "db"
            seed(path)
            model = Mock(side_effect=AssertionError("Must not call model"))
            report = evaluate_cases(path, [{"id": "relative", "question": "CPU yesterday?", "expected_status": "unsupported"}], model)
            model.assert_not_called()
            self.assertEqual(report["passed"], 1)
            self.assertEqual(report["results"][0]["decision_source"], "application")


if __name__ == "__main__":
    unittest.main()
