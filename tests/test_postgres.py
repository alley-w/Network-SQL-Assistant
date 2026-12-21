"""Optional integration suite. pgserver creates a disposable local PostgreSQL cluster."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from network_sql.workspace import open_workspace
from network_sql.repair import CorrectableQueryError


@unittest.skipUnless(os.getenv("TEST_EMBEDDED_POSTGRES") == "1", "Opt in with TEST_EMBEDDED_POSTGRES=1")
class PostgreSQLTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import pgserver
        import psycopg
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        server = pgserver.get_server(Path(tmp.name) / "db")
        cls.addClassCleanup(server.cleanup)
        with psycopg.connect(server.get_uri()) as db:
            db.execute("""
                CREATE ROLE reporter LOGIN;
                CREATE SCHEMA reporting;
                CREATE TABLE reporting.regions(id int PRIMARY KEY, name text);
                CREATE TABLE reporting.shops(id int PRIMARY KEY, region int REFERENCES reporting.regions);
                CREATE TABLE reporting.receipts(shop int REFERENCES reporting.shops, amount int);
                CREATE TABLE reporting.private_notes(note text);
                INSERT INTO reporting.regions VALUES (1, 'North');
                INSERT INTO reporting.shops VALUES (1, 1);
                INSERT INTO reporting.receipts VALUES (1, 10), (1, 20);
                GRANT USAGE ON SCHEMA reporting TO reporter;
                GRANT SELECT ON reporting.regions, reporting.shops, reporting.receipts TO reporter;
            """)
        dsn = psycopg.conninfo.make_conninfo(server.get_uri(), user="reporter")
        cls.enterClassContext(patch.dict(os.environ, {
            "ASSISTANT_POSTGRES_DSN": dsn, "ASSISTANT_PG_SCHEMA": "reporting", "ASSISTANT_TABLES": ""}))
        cls.source = open_workspace("postgres")

    def test_prompt_and_joins(self):
        messages, tables = self.source.prompt("Total receipts by region")
        prompt = messages[0]["content"]
        self.assertIn("PostgreSQL", prompt)
        self.assertIn('"shops"."region" = "regions"."id"', prompt)
        self.assertNotIn("private_notes", prompt)
        self.assertNotIn("reporter", prompt)
        result = self.source.execute("""
          WITH totals AS (SELECT shop, sum(amount) AS revenue FROM receipts GROUP BY shop)
          SELECT r.name, sum(t.revenue) FROM totals t JOIN shops s ON s.id=t.shop
          JOIN regions r ON r.id=s.region GROUP BY r.name
        """, tables)
        self.assertEqual(result["rows"], [["North", 30]])

    def test_unknown_column_allows_one_repair(self):
        with self.assertRaises(CorrectableQueryError):
            self.source.execute("SELECT unknown_field FROM shops")

    def test_restricted_queries(self):
        for sql in ("DELETE FROM shops", "SELECT * FROM private_notes", "SELECT * FROM pg_catalog.pg_roles",
                    "SELECT * FROM shops; DROP TABLE shops", "SELECT pg_sleep(1) FROM shops",
                    "SELECT * INTO new_table FROM shops", "SELECT * FROM shops FOR UPDATE"):
            with self.subTest(sql=sql), self.assertRaises(ValueError):
                self.source.execute(sql)
        self.assertEqual(self.source.execute("SELECT count(*) FROM shops")["rows"], [[1]])
