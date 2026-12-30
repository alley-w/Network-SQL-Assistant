"""The network prompt must describe the selected snapshot, and only that snapshot."""
import contextlib
import io
import json
import re
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from network_sql.database import seed
from network_sql.evaluate_model import evaluate_reference_cases
from network_sql.executor import execute_query
from network_sql.llm import build_messages
from network_sql.network_prompt import day_note, examples
from network_sql.operations_demo import create_snapshot
from network_sql.source import read_only_connection

FIXTURES = Path(__file__).resolve().parents[1] / "network_sql" / "fixtures"


class NetworkPromptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.core, cls.operations = Path(directory.name) / "core.db", Path(directory.name) / "operations.db"
        seed(cls.core)
        create_snapshot(cls.operations)

    def messages(self, path, question):
        with closing(read_only_connection(path)) as db:
            return build_messages(db, question)

    def prompt(self, path):
        return self.messages(path, "Count devices")[0]["content"]

    def test_join_keys_follow_the_snapshot(self):
        core, operations = self.prompt(self.core), self.prompt(self.operations)
        for join in ["device_metrics.device_id = devices.id", "devices.site_id = sites.id"]:
            self.assertIn(join, core)
            self.assertIn(join, operations)
        for join in ["network_metrics.device_id = devices.id", "alert_occurrences.alert_id = alert_definitions.id",
                     "alert_occurrences.device_id = devices.id"]:
            self.assertNotIn(join, core)
            self.assertIn(join, operations)

    def test_absent_measurements_are_listed_as_unavailable(self):
        def unavailable(text):
            return re.search(r"Not recorded in this snapshot: (.*)", text).group(1)
        core, operations = unavailable(self.prompt(self.core)), unavailable(self.prompt(self.operations))
        for topic in ["packet loss", "response time", "alerts"]:
            self.assertIn(topic, core)
            self.assertNotIn(topic, operations)
        for topic in ["interface", "outage", "firmware"]:
            self.assertIn(topic, core)
            self.assertIn(topic, operations)

    def test_operational_rules_need_operational_tables(self):
        core, operations = self.prompt(self.core), self.prompt(self.operations)
        for rule in ["cleared_at", "snapshot_context", "response_ms", "Acknowledgment is not clearance"]:
            self.assertNotIn(rule, core)
            self.assertIn(rule, operations)

    def test_interpretation_limits_are_preserved(self):
        core, operations = self.prompt(self.core), self.prompt(self.operations)
        for text in (core, operations):
            self.assertIn("not an incident or an outage", text)
            self.assertIn("Missing history is not downtime", text)
            self.assertIn("return UNSUPPORTED", text)
            self.assertIn("No outage durations or SLA availability can be derived from sparse measurements", text)
        for limit in ["not zero latency", "not notifications", "never use the system clock", "Correlation is not root cause"]:
            self.assertIn(limit, operations)

    def test_examples_are_answered_turns_that_run_on_their_own_snapshot(self):
        for path, tables in [(self.core, {"sites", "devices", "device_metrics"}),
                             (self.operations, {"sites", "devices", "device_metrics", "network_metrics",
                                                "alert_definitions", "alert_occurrences", "snapshot_context"})]:
            messages = self.messages(path, "Count devices")
            self.assertEqual([m["role"] for m in messages], ["system"] + ["user", "assistant"] * len(examples(tables)) + ["user"])
            self.assertEqual(messages[-1]["content"], "Count devices")
            shown = [(q["content"], a["content"]) for q, a in zip(messages[1:-1:2], messages[2:-1:2])]
            self.assertEqual(shown, [(question + day_note(question), sql) for question, sql in examples(tables)])
            self.assertGreaterEqual(sum(sql == "UNSUPPORTED" for _, sql in shown), 2)
            for question, sql in shown:
                with self.subTest(path=path.name, question=question):
                    if sql != "UNSUPPORTED":
                        self.assertTrue(execute_query(path, sql, tables=tables)["rows"])

    def test_explicit_days_are_resolved_beside_the_question(self):
        final = self.messages(self.core, "Samples on November 3, 2026 UTC?")[-1]["content"]
        self.assertTrue(final.startswith("Samples on November 3, 2026 UTC?\n"))
        self.assertIn("'2026-11-03 00:00:00'", final)
        self.assertIn("'2026-11-04 00:00:00'", final)
        with closing(read_only_connection(self.core)) as db:
            relative = build_messages(db, "Samples yesterday?", "2026-11-04")[-1]["content"]
        self.assertIn("'2026-11-03 00:00:00'", relative)

    def test_recommended_duration_arithmetic_is_exact(self):
        self.assertIn("(unixepoch(later) - unixepoch(earlier)) / 60.0", self.prompt(self.core))
        self.assertFalse(any("julianday" in sql for _, sql in examples({"sites", "devices", "device_metrics", "network_metrics",
                                                                      "alert_definitions", "alert_occurrences", "snapshot_context"})))
        delays = "(unixepoch(acknowledged_at) - unixepoch(triggered_at)) / 60.0"
        exact = execute_query(self.operations, f"SELECT id FROM alert_occurrences WHERE {delays} > 5 ORDER BY id")
        self.assertEqual(exact["rows"], [[3], [4]])

    def test_blocked_text_matching_is_disclosed(self):
        self.assertIn("LIKE is not available", self.prompt(self.core))
        with self.assertRaisesRegex(ValueError, "LIKE"):
            execute_query(self.core, "SELECT hostname FROM devices WHERE hostname LIKE 'site%'")

    def test_examples_do_not_leak_evaluation_answers(self):
        def normalize(text):
            return re.sub(r"\W+", " ", text).casefold().strip()
        everything = {"sites", "devices", "device_metrics", "network_metrics",
                      "alert_definitions", "alert_occurrences", "snapshot_context"}
        shown = examples(everything)
        for file in FIXTURES.glob("*.json"):
            cases = json.loads(file.read_text())
            if not isinstance(cases, list):
                continue
            for case in cases:
                for question, sql in shown:
                    self.assertNotEqual(normalize(question), normalize(case["question"]))
                    if "sql" in case:
                        self.assertNotEqual(normalize(sql), normalize(case["sql"]))

    def test_records_stay_out_of_the_prompt(self):
        for path in (self.core, self.operations):
            text = json.dumps(self.messages(path, "Count devices"))
            for table, column in [("devices", "hostname"), ("sites", "name")]:
                for (value,) in execute_query(path, f"SELECT {column} FROM {table}")["rows"]:
                    self.assertNotIn(value, text)
        for (value,) in execute_query(self.operations, "SELECT name FROM alert_definitions")["rows"]:
            self.assertNotIn(value, json.dumps(self.messages(self.operations, "Count devices")))

    def test_prompt_fits_a_small_local_context(self):
        # Local baselines used a 2,048-token context with 220 tokens reserved for SQL.
        for path, limit in [(self.core, 5500), (self.operations, 8000)]:
            self.assertLess(sum(len(m["content"]) for m in self.messages(path, "Count devices")), limit)


class DevelopmentSuiteTests(unittest.TestCase):
    """Prompt tuning may use these cases. The other suites stay held out."""

    def setUp(self):
        self.cases = json.loads((FIXTURES / "development_cases.json").read_text())

    def test_reference_queries_match_the_operations_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "operations.db"
            create_snapshot(path)
            with contextlib.redirect_stdout(io.StringIO()):
                report = evaluate_reference_cases(path, [case for case in self.cases if "sql" in case])
        self.assertEqual((report["passed"], report["total"]), (16, 16))
        self.assertEqual(sum(case.get("expected_status") == "unsupported" for case in self.cases), 5)

    def test_questions_are_not_shared_with_held_out_suites(self):
        questions = {case["question"].casefold() for case in self.cases}
        for name in ["evaluation_round2.json", "orion_cases.json", "operations_cases.json"]:
            held_out = {case["question"].casefold() for case in json.loads((FIXTURES / name).read_text())}
            self.assertFalse(questions & held_out, name)


if __name__ == "__main__":
    unittest.main()
