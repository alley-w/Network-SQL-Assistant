import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from network_sql.database import seed
from network_sql.executor import execute_query


class QueryTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "network.db"
        seed(self.path)

    def test_reference_answers(self):
        for case in json.loads((Path(__file__).resolve().parents[1] / "network_sql" / "fixtures" / "examples.json").read_text()):
            with self.subTest(case=case["id"]):
                self.assertEqual(execute_query(self.path, case["sql"])["rows"], case["expected_rows"])

    def test_blocked_operations(self):
        statements = [
            "DELETE FROM devices;", "UPDATE devices SET hostname = 'changed';",
            "INSERT INTO sites VALUES (4, 'Other');", "DROP TABLE devices;",
            "CREATE TABLE other (id);", "PRAGMA query_only = OFF;",
            "ATTACH DATABASE ':memory:' AS other;", "BEGIN;",
            "SELECT * FROM sqlite_master;", "SELECT load_extension('anything');",
            "SELECT randomblob(100000000);", "SELECT * FROM pragma_database_list;",
            "SELECT * FROM devices; DELETE FROM devices;",
            "WITH d AS (SELECT 1) DELETE FROM devices;",
        ]
        for sql in statements:
            with self.subTest(sql=sql), self.assertRaises(ValueError):
                execute_query(self.path, sql)
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM devices").fetchone()[0], 6)

    def test_cte_and_semicolon_in_literal(self):
        result = execute_query(self.path, "WITH d AS (SELECT hostname FROM devices) SELECT COUNT(*) FROM d;")
        self.assertEqual(result["rows"], [[6]])
        self.assertEqual(execute_query(self.path, "SELECT ';' AS punctuation;")["rows"], [[";"]])

    def test_result_cap(self):
        result = execute_query(self.path, "SELECT * FROM device_metrics;")
        self.assertEqual(len(result["rows"]), 100)
        self.assertTrue(result["truncated"])

    def test_expensive_query_stops(self):
        with self.assertRaisesRegex(ValueError, "interrupted"):
            execute_query(self.path, "SELECT COUNT(*) FROM device_metrics a CROSS JOIN device_metrics b CROSS JOIN device_metrics c;", timeout_seconds=0.001)

    def test_invalid_and_unsupported(self):
        for sql in ["", "UNSUPPORTED", "SELECT unknown FROM devices", "x" * 20001]:
            with self.subTest(sql=sql[:30]), self.assertRaises(ValueError):
                execute_query(self.path, sql)


    def test_binary_and_infinite_results_are_rejected_before_render_or_report(self):
        for sql in ["SELECT X'00FF'", 'SELECT 1e999', 'SELECT -1e999']:
            with self.subTest(sql=sql), self.assertRaisesRegex(ValueError, 'finite numbers'):
                execute_query(self.path, sql)
        self.assertEqual(execute_query(self.path, 'SELECT NULL, 1.5, -2, \'text\'')['rows'], [[None, 1.5, -2, 'text']])

    def test_invalid_limit_types_raise_readable_errors(self):
        for limits in [dict(max_rows=True), dict(max_rows=1.5), dict(timeout_seconds='2'), dict(timeout_seconds=float('nan'))]:
            with self.subTest(limits=limits), self.assertRaises(ValueError):
                execute_query(self.path, 'SELECT 1', **limits)


if __name__ == "__main__":
    unittest.main()
