"""Provision a fresh database on the local GitHub runner. Never use application credentials."""
from contextlib import closing, contextmanager
import os
import secrets
import subprocess
import sys
import time
import unittest
from unittest.mock import patch


def seed(cur):
    for statement in (
        "CREATE TABLE regions(id int PRIMARY KEY, name varchar(40))",
        "CREATE TABLE shops(id int PRIMARY KEY, region_id int, FOREIGN KEY(region_id) REFERENCES regions(id))",
        "CREATE TABLE receipts(id int PRIMARY KEY, shop_id int, amount int, FOREIGN KEY(shop_id) REFERENCES shops(id))",
        "CREATE TABLE private_notes(note varchar(30))",
        "INSERT INTO regions VALUES(1, 'North')",
        "INSERT INTO shops VALUES(1, 1)",
        "INSERT INTO receipts VALUES " + ",".join(f"({i},1,1)" for i in range(120)),
    ):
        cur.execute(statement)


@contextmanager
def mysql():
    import pymysql
    password = secrets.token_hex(20)
    database = "ql_" + secrets.token_hex(6)
    user = "reader_" + secrets.token_hex(5)
    with pymysql.connect(host="127.0.0.1", user="root", password="root", autocommit=True) as db:
        with db.cursor() as cur:
            cur.execute(f"CREATE DATABASE {database}")
            cur.execute(f"USE {database}")
            seed(cur)
            cur.execute(f"CREATE USER '{user}'@'localhost' IDENTIFIED BY %s", (password,))
            for table in ("regions", "shops", "receipts"):
                cur.execute(f"GRANT SELECT ON {database}.{table} TO '{user}'@'localhost'")
            try:
                with patch.dict(os.environ, {"ASSISTANT_MYSQL_DSN": f"mysql://{user}:{password}@127.0.0.1/{database}"}):
                    yield
            finally:
                cur.execute(f"DROP USER '{user}'@'localhost'")
                cur.execute(f"DROP DATABASE {database}")


@contextmanager
def sqlserver():
    import pyodbc
    # A NO REVERT impersonation must never be reused by the next connection.
    pyodbc.pooling = False
    driver = next(d for d in reversed(pyodbc.drivers()) if d.startswith("ODBC Driver ") and d.endswith(" for SQL Server"))
    instance = "QueryLens" + secrets.token_hex(5)
    subprocess.run(["sqllocaldb", "create", instance], check=True)
    connstr = (f"DRIVER={{{driver}}};SERVER=(localdb)\\{instance};Trusted_Connection=yes;"
               "TrustServerCertificate=yes;DATABASE=")
    real_connect = pyodbc.connect
    try:
        # A freshly created instance can fail its first startup on hosted Windows.
        # Wait for a real connection. Never retry the tests or their assertions.
        for attempt in range(3):
            try:
                subprocess.run(["sqllocaldb", "start", instance], check=True, timeout=45)
                master = real_connect(connstr + "master", autocommit=True, timeout=5)
                break
            except (subprocess.SubprocessError, pyodbc.OperationalError):
                if attempt == 2:
                    raise
                time.sleep(3)
        with closing(master) as admin:
            admin.execute("CREATE DATABASE querylens")
        with closing(real_connect(connstr + "querylens", autocommit=True)) as admin:
            seed(admin.cursor())
            admin.execute("CREATE USER report_reader WITHOUT LOGIN")
            for table in ("regions", "shops", "receipts"):
                admin.execute(f"GRANT SELECT ON dbo.{table} TO report_reader")

        def as_reader(*args, **kwargs):
            # LocalDB uses the runner's Windows identity. Drop to the reporting
            # user on each real ODBC connection before the adapter sees it.
            conn = real_connect(*args, **{**kwargs, "autocommit": True})
            conn.execute("EXECUTE AS USER = 'report_reader' WITH NO REVERT")
            conn.autocommit = kwargs.get("autocommit", False)
            return conn

        with patch.dict(os.environ, {"ASSISTANT_TSQL_ODBC": connstr + "querylens"}), \
                patch.object(pyodbc, "connect", side_effect=as_reader):
            yield
    finally:
        subprocess.run(["sqllocaldb", "stop", instance, "-k"], check=False)
        subprocess.run(["sqllocaldb", "delete", instance], check=False)


if __name__ == "__main__":
    if os.getenv("GITHUB_ACTIONS") != "true" or os.getenv("QL_RUNNER") != "github-hosted":
        sys.exit("Run only on disposable GitHub-hosted runners.")
    kind = sys.argv[1]
    with {"mysql-live": mysql, "tsql-live": sqlserver}[kind](), patch.dict(os.environ, {"QL_FIXTURE_KIND": kind}):
        suite = unittest.defaultTestLoader.loadTestsFromName("tests.test_reporting.ReportingServerTests")
        class FixtureResult(unittest.TextTestResult):
            def addError(self, test, err):
                # Only the disposable runner may expose underlying driver errors.
                if err[1].__context__ is not None:
                    err[1].__suppress_context__ = False
                super().addError(test, err)

        result = unittest.TextTestRunner(verbosity=2, resultclass=FixtureResult).run(suite)
        if result.skipped or not result.wasSuccessful():
            sys.exit(1)
