import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest
from network_sql.workspace import open_workspace, OLIST


class CustomSourceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "shop #1.db"
        with sqlite3.connect(self.path) as db:
            db.executescript("""
                CREATE TABLE writers(id INTEGER PRIMARY KEY, name TEXT);
                CREATE TABLE books(id INTEGER PRIMARY KEY, author INTEGER REFERENCES writers);
                CREATE TABLE loans(book INTEGER REFERENCES books, quantity INT);
                CREATE TABLE "sales notes"("note text" TEXT);
                CREATE TABLE payroll(salary INT);
                CREATE TABLE snapshot_metadata(secret TEXT);
                INSERT INTO writers VALUES(1, 'Example writer');
                INSERT INTO books VALUES(2, 1);
                INSERT INTO loans VALUES(2, 8);
                INSERT INTO "sales notes" VALUES('private row');
            """)
        self.enterContext(patch.dict(os.environ, {
            "ASSISTANT_SQLITE_PATH": str(self.path), "ASSISTANT_POSTGRES_DSN": "",
            "ASSISTANT_TABLES": "writers,books,loans,sales notes"}))
        self.source = open_workspace("sqlite")

    def test_graph_includes_unmentioned_bridge_and_omits_data(self):
        question = "Total loans by writer"
        _, ranked = self.source.prompt(question, mode="ranked")
        self.assertEqual(set(ranked), {"writers", "loans"})
        messages, tables = self.source.prompt(question)
        self.assertEqual(set(tables), {"books", "writers", "loans"})
        prompt = messages[0]["content"]
        self.assertIn('"books"."author" = "writers"."id"', prompt)
        for text in ("Example writer", "payroll", "CPU", "snapshot_metadata", str(self.path)):
            self.assertNotIn(text, prompt)
        result = self.source.execute("""
            SELECT w.name, sum(l.quantity) FROM writers w JOIN books b ON b.author=w.id
            JOIN loans l ON l.book=b.id GROUP BY w.id
        """, tables)
        self.assertEqual(result["rows"], [["Example writer", 8]])

    def test_permissions_are_independent_of_model(self):
        for sql in ("SELECT * FROM payroll", "SELECT * FROM snapshot_metadata", "DROP TABLE books",
                    "SELECT * FROM sqlite_master", "ATTACH DATABASE ':memory:' AS m"):
            with self.subTest(sql=sql), self.assertRaises(ValueError):
                self.source.execute(sql)
        with self.assertRaises(ValueError):
            self.source.execute("SELECT * FROM books", ["loans"])
        self.assertEqual(self.source.execute('SELECT "note text" FROM "sales notes"')["rows"], [["private row"]])
        with patch.dict(os.environ, {"ASSISTANT_TABLES": "typo"}), self.assertRaises(ValueError):
            open_workspace("sqlite")

    def test_ui_switch_invalidates_sql_and_results(self):
        app_path = str(Path(__file__).resolve().parents[1] / "ui.py")
        with patch("network_sql.ui.generate_sql", return_value="SELECT sum(quantity) FROM loans") as model:
            app = AppTest.from_file(app_path).run()
            app.sidebar.selectbox[0].select("sqlite").run()
            app.text_area[0].input("How many loans?").run()
            app.button[0].click().run()
            self.assertFalse(app.exception)
            self.assertIn("loans", model.call_args.args[0][0]["content"])
            app.button[1].click().run()
            self.assertEqual(app.dataframe[0].value.iloc[0, 0], 8)
            app.sidebar.selectbox[0].select("network").run()
            self.assertFalse(app.exception)
            self.assertFalse(app.dataframe)
            self.assertFalse(app.code)
            self.assertEqual(app.text_area[0].value, "")

    def test_operations_snapshot_and_custom_source_stay_separate(self):
        app_path = str(Path(__file__).resolve().parents[1] / "ui.py")
        with patch("network_sql.ui.generate_sql", side_effect=[
            "SELECT COUNT(*) FROM alert_occurrences", "SELECT SUM(quantity) FROM loans"
        ]) as model:
            app = AppTest.from_file(app_path).run()
            app.selectbox(key="dataset").select("SolarWinds operations demo").run()
            app.radio(key="question_mode").set_value("Ask a model").run()
            app.text_area[0].input("How many alerts?").run()
            app.button[0].click().run()
            self.assertIn("alert_occurrences", app.session_state.answer["tables"])
            self.assertNotIn("snapshot_metadata", app.session_state.answer["tables"])
            app.button[1].click().run()
            self.assertEqual(app.dataframe[0].value.iloc[0, 0], 12)

            app.selectbox(key="active_database").select("sqlite").run()
            for key in ("answer", "result", "generation_cache", "question_mode"):
                self.assertNotIn(key, app.session_state)
            app.text_area[0].input("Total loans?").run()
            app.button[0].click().run()
            self.assertNotIn("alert_occurrences", model.call_args.args[0][0]["content"])
            app.button[1].click().run()
            self.assertEqual(app.dataframe[0].value.iloc[0, 0], 8)

            app.selectbox(key="active_database").select("network").run()
            self.assertFalse(app.exception)
            self.assertFalse(app.dataframe)
            self.assertEqual(app.selectbox(key="dataset").value, "SolarWinds operations demo")
            self.assertEqual(app.radio(key="question_mode").value, "Guided offline demo")
            self.assertEqual(model.call_count, 2)

    @unittest.skipUnless(OLIST.is_file(), "Requires the optional Olist snapshot")
    def test_olist_offline_followup(self):
        source = open_workspace("olist")
        first = source.offline("Monthly revenue in 2017")
        rows = source.execute(first["sql"], first["tables"])["rows"]
        self.assertEqual(rows[10], ["2017-11", 987648.07])
        second = source.offline("What about 2018?", first["intent"])
        self.assertEqual(len(source.execute(second["sql"], second["tables"])["rows"]), 8)
