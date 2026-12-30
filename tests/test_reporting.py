"""Reporting policy tests and opt-in checks against disposable CI servers."""
from contextlib import redirect_stdout
import io
import os
import unittest
from unittest.mock import patch

from network_sql.reporting import reviewed_sql
from network_sql.workspace import open_workspace, options
from network_sql.repair import CorrectableQueryError


class ReportingPolicyTests(unittest.TestCase):
    def test_both_dialects_enforce_scope(self):
        for dialect in ("mysql", "tsql"):
            for sql in ("DELETE FROM shops", "SELECT * FROM shops; SELECT 1",
                        "SELECT * FROM private_notes", "SELECT * FROM another.shops",
                        "SELECT * FROM shops WHERE id IN (SELECT id FROM hidden)",
                        "SELECT * INTO elsewhere FROM shops", "SELECT sleep(3) FROM shops",
                        "SELECT * FROM shops FOR UPDATE", "SELECT * FROM shops UNION SELECT * FROM hidden"):
                with self.subTest(sql=sql, dialect=dialect), self.assertRaises(ValueError):
                    reviewed_sql(sql, dialect, "sales", {"shops"})

    def test_bounded_and_quoted(self):
        self.assertEqual(reviewed_sql("SELECT * FROM shops LIMIT 500", "mysql", "sales", {"shops"}),
                         "SELECT * FROM `sales`.`shops` LIMIT 101")
        self.assertEqual(reviewed_sql("SELECT TOP (20) * FROM shops", "tsql", "sales", {"shops"}),
                         "SELECT TOP 20 * FROM [sales].[shops]")

    def test_live_and_export_options_do_not_shadow_each_other(self):
        with patch.dict(os.environ, {"ASSISTANT_MYSQL_DSN": "mysql://example",
                                     "ASSISTANT_MYSQL_DDL": "tables.sql"}):
            self.assertIn("mysql", options())
            self.assertIn("mysql-live", options())

    def test_mysql_uses_verified_tls_and_sanitizes_failures(self):
        import pymysql
        from network_sql.mysql import settings
        with patch.dict(os.environ, {"ASSISTANT_MYSQL_DSN": "mysql://report:secret@example.com/sales"}):
            self.assertTrue(settings()["ssl_verify_identity"])
            with patch.object(pymysql, "connect", side_effect=pymysql.OperationalError(1045, "secret")):
                with self.assertRaises(ValueError) as failure:
                    open_workspace("mysql-live")
                self.assertNotIn("secret", str(failure.exception))

    def test_odbc_diagnostics_do_not_leak(self):
        import pyodbc
        with patch.dict(os.environ, {"ASSISTANT_TSQL_ODBC": "PWD=secret"}):
            with patch.object(pyodbc, "connect", side_effect=pyodbc.Error("secret")):
                with self.assertRaises(ValueError) as failure:
                    open_workspace("tsql-live")
                self.assertNotIn("secret", str(failure.exception))


@unittest.skipUnless(os.getenv("QL_FIXTURE_KIND"), "Requires disposable reporting fixture")
class ReportingServerTests(unittest.TestCase):
    def setUp(self):
        self.source = open_workspace(os.environ["QL_FIXTURE_KIND"])

    def test_discovery_and_cte_join(self):
        source = self.source
        self.assertEqual(set(source.catalog), {"shops", "receipts", "regions"})
        self.assertIn(("region_id", "regions", "id"), source.catalog["shops"].links)
        messages, tables = source.prompt("Total receipts by region")
        self.assertNotIn("private_notes", messages[0]["content"])
        result = source.execute("""
            WITH totals AS (SELECT shop_id, SUM(amount) AS revenue FROM receipts GROUP BY shop_id)
            SELECT r.name, SUM(t.revenue) FROM totals t JOIN shops s ON s.id=t.shop_id
            JOIN regions r ON r.id=s.region_id GROUP BY r.name
        """, tables)
        self.assertEqual(result["rows"], [["North", 120]])

    def test_cli_review_and_execute(self):
        from network_sql.generate import main
        args = ["generate.py", "--source", self.source.kind, "How many shops?"]
        sql = "SELECT COUNT(*) AS total FROM shops"
        with patch("network_sql.generate.generate_sql", return_value=sql) as generate:
            for execute in (False, True):
                output = io.StringIO()
                with patch("sys.argv", args + (["--execute"] if execute else [])), redirect_stdout(output):
                    self.assertEqual(main(), 0)
                self.assertIn(sql, output.getvalue())
                self.assertEqual('"rows"' in output.getvalue(), execute)
            prompt = generate.call_args.args[0][0]["content"]
            self.assertIn("TOP (100)" if self.source.dialect == "tsql" else "backticks", prompt)

    def test_cap_and_column_failure(self):
        result = self.source.execute("SELECT id FROM receipts ORDER BY id")
        self.assertEqual(len(result["rows"]), 100)
        self.assertTrue(result["truncated"])
        with self.assertRaises(CorrectableQueryError):
            self.source.execute("SELECT missing FROM receipts")

    def test_query_limits_and_unchanged_data(self):
        for sql in ("DELETE FROM shops", "SELECT * FROM private_notes", "SELECT * FROM other.shops"):
            with self.assertRaises(ValueError):
                self.source.execute(sql)
        self.assertEqual(self.source.execute("SELECT COUNT(*) FROM shops")["rows"], [[1]])
