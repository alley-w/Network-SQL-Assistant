"""Correction hints may name selected schema, but never data, raw errors or hidden tables."""
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from network_sql.database import seed
from network_sql.executor import execute_query
from network_sql.operations_demo import create_snapshot
from network_sql.repair import CorrectableQueryError, correction_prompt


class CorrectionHintTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "network.db"
        seed(self.path)

    def hint(self, sql, **options):
        with self.assertRaises(CorrectableQueryError) as context:
            execute_query(self.path, sql, **options)
        return str(context.exception)

    def test_misplaced_column_names_its_table_and_join(self):
        hint = self.hint("SELECT m.hostname FROM device_metrics m")
        self.assertIn("hostname is a column of devices", hint)
        self.assertIn("device_metrics.device_id = devices.id", hint)

    def test_unjoined_alias_names_the_missing_table(self):
        hint = self.hint("SELECT s.name FROM devices d")
        self.assertIn("name is a column of sites", hint)
        self.assertIn("devices.site_id = sites.id", hint)

    def test_distant_table_gets_the_whole_join_path(self):
        hint = self.hint("SELECT m.name FROM device_metrics m")
        self.assertIn("device_metrics.device_id = devices.id; devices.site_id = sites.id", hint)

    def test_wrong_alias_does_not_suggest_another_join(self):
        hint = self.hint("SELECT m.hostname FROM device_metrics m JOIN devices d ON d.id = m.device_id")
        self.assertIn("hostname is a column of devices", hint)
        self.assertIn("alias", hint)
        self.assertNotIn("Join", hint)

    def test_wrong_side_of_a_join_names_the_real_key(self):
        for sql in ["SELECT d.hostname FROM device_metrics m JOIN devices d ON m.device_id = d.device_id",
                    "SELECT s.name FROM devices d JOIN sites s ON d.site_id = s.site_id"]:
            key = "device_metrics.device_id = devices.id" if "device_metrics" in sql else "devices.site_id = sites.id"
            with self.subTest(sql=sql):
                self.assertIn(key, self.hint(sql))

    def test_foreign_key_used_on_its_target_points_to_the_target_key(self):
        for sql in ["SELECT d.hostname FROM device_metrics m JOIN devices d ON m.device_id = d.device_id",
                    "SELECT d.hostname FROM device_metrics AS m JOIN devices AS D ON m.device_id = d.device_id",
                    "SELECT devices.device_id FROM devices JOIN device_metrics m ON m.device_id = devices.id"]:
            with self.subTest(sql=sql):
                hint = self.hint(sql)
                self.assertIn("devices has no device_id column. Use devices.id, as in device_metrics.device_id = devices.id.", hint)
                # Following "qualify it" literally would compare the foreign key with itself.
                self.assertNotIn("Qualify", hint)

    def test_shared_column_prefers_the_nearest_owner(self):
        create_snapshot(self.path.with_name("operations.db"))
        self.path = self.path.with_name("operations.db")
        hint = self.hint("SELECT m.severity FROM alert_occurrences m")
        self.assertIn("alert_occurrences.alert_id = alert_definitions.id", hint)
        self.assertNotIn("device_metrics", hint)
        self.assertNotIn("network_metrics", self.hint("SELECT d.device_id FROM devices d JOIN device_metrics m ON m.device_id = d.id"))

    def test_near_miss_names_suggest_schema_columns(self):
        self.assertIn("devices.device_type", self.hint("SELECT type FROM devices"))
        self.assertIn("device_metrics.cpu_pct", self.hint("SELECT cpu_usage FROM device_metrics"))

    def test_correction_offers_refusal_only_when_the_column_is_absent(self):
        for sql, offered in [("SELECT hostname FROM device_metrics", False), ("SELECT bandwidth FROM device_metrics", True)]:
            with self.subTest(sql=sql):
                with self.assertRaises(CorrectableQueryError) as context:
                    execute_query(self.path, sql)
                followup = correction_prompt([], sql, context.exception)[-1]["content"]
                self.assertEqual("UNSUPPORTED" in followup, offered)

    def test_column_match_ignores_case_and_quotes(self):
        self.assertIn("hostname is a column of devices", self.hint("SELECT m.[HostName] FROM device_metrics m"))

    def test_unknown_names_are_not_echoed(self):
        hint = self.hint("SELECT hostname FROM devices WHERE site_id = Vancouver")
        self.assertNotIn("Vancouver", hint)
        self.assertNotIn("no such column", hint)
        self.assertIn("not in the listed tables", hint)

    def test_hint_never_names_an_unselected_table(self):
        hint = self.hint("SELECT hostname FROM device_metrics", tables={"device_metrics"})
        self.assertNotIn("devices", hint)
        self.assertIn("not in the listed tables", hint)

    def test_missing_table_lists_only_tables_in_this_snapshot(self):
        hint = self.hint("SELECT * FROM interfaces")
        self.assertIn("device_metrics, devices, sites", hint)
        self.assertNotIn("interfaces", hint)
        self.assertNotIn("alert_occurrences", hint)

    def test_multiline_select_is_still_correctable(self):
        for sql in ["SELECT\n  m.hostname\nFROM device_metrics m", "WITH\n x AS (SELECT 1) SELECT hostname FROM device_metrics"]:
            with self.subTest(sql=sql):
                self.assertIn("hostname is a column of devices", self.hint(sql))

    def test_custom_identifiers_are_quoted_when_needed(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executescript('CREATE TABLE "Order Lines" (id INTEGER PRIMARY KEY, "Unit Price" REAL);'
                             "CREATE TABLE notes (id INTEGER PRIMARY KEY);")
        hint = self.hint('SELECT n."Unit Price" FROM notes n', tables={"Order Lines", "notes"})
        self.assertIn('"Unit Price" is a column of "Order Lines"', hint)


if __name__ == "__main__":
    unittest.main()
