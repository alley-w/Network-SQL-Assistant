from pathlib import Path
import os
import tempfile
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from network_sql.workspace import open_workspace


class ExportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "export.sql"
        self.enterContext(patch.dict(os.environ, {"ASSISTANT_TABLES": "", "ASSISTANT_GLOSSARY": ""}))

    def test_mysql_foreign_key_and_omitted_defaults(self):
        self.path.write_text("""
            CREATE TABLE `offices` (`id` INT PRIMARY KEY, `public name` VARCHAR(50) DEFAULT 'secret');
            CREATE TABLE `staff` (id INT, site INT,
                PRIMARY KEY (id), FOREIGN KEY (site) REFERENCES offices(id));
        """)
        source = open_workspace("mysql", ddl_path=self.path)
        messages, _ = source.prompt("Count staff by office")
        system = messages[0]["content"]
        self.assertIn("MySQL", system)
        self.assertIn("`staff`.`site` = `offices`.`id`", system)
        self.assertNotIn("secret", system)
        with self.assertRaisesRegex(ValueError, "review only"):
            source.execute("SELECT * FROM offices")

    def test_tsql_review_and_download(self):
        self.path.write_text("""
            CREATE TABLE [dbo].[Hub] ([Hub ID] int primary key)
            GO
            CREATE TABLE [dbo].[Device] (addr varchar(50), hub int REFERENCES [dbo].[Hub]([Hub ID]))
            GO
        """)
        with patch.dict(os.environ, {"ASSISTANT_TSQL_DDL": str(self.path)}), patch(
                "network_sql.ui.generate_sql", return_value="SELECT TOP (2) * FROM [Hub]") as model:
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "ui.py")).run()
            app.sidebar.selectbox[0].select("tsql").run()
            self.assertFalse(app.exception)
            app.text_area[0].input("Show two hubs").run()
            app.button[0].click().run()
            self.assertFalse(app.exception)
            prompt = model.call_args.args[0][0]["content"]
            self.assertIn("[Device].[hub] = [Hub].[Hub ID]", prompt)
            self.assertIn("TOP (100)", prompt)
            self.assertFalse(any(b.label == "Run query" for b in app.button))
            self.assertEqual(len(app.get("download_button")), 1)

    def test_non_schema_statements_are_rejected(self):
        for extra in ("INSERT INTO abc VALUES(7)", "CREATE TABLE other AS SELECT * FROM abc", "DROP TABLE abc"):
            self.path.write_text("CREATE TABLE abc (id int); " + extra)
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                open_workspace("mysql", ddl_path=self.path)
