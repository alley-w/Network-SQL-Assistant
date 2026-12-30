"""MySQL 8 adapter. Use a reporting login with direct SELECT grants."""
from contextlib import contextmanager, closing
import os
from urllib.parse import unquote, urlsplit

import pymysql

from network_sql.repair import CorrectableQueryError
from network_sql.reporting import catalog_from_rows, results, reviewed_sql


def settings():
    try:
        uri = urlsplit(os.environ.get("ASSISTANT_MYSQL_DSN", ""))
        database = unquote(uri.path.removeprefix("/"))
        if (uri.scheme != "mysql" or not uri.hostname or not uri.username or not database
                or "/" in database or uri.query or uri.fragment
                or database.casefold() in {"mysql", "sys", "information_schema", "performance_schema"}):
            raise ValueError
        config = dict(host=uri.hostname, port=uri.port or 3306, database=database,
                      user=unquote(uri.username), password=unquote(uri.password or ""))
    except ValueError:
        raise ValueError("Configure ASSISTANT_MYSQL_DSN with a MySQL URL and one reporting database.") from None
    ca = os.getenv("ASSISTANT_MYSQL_CA") or None
    if ca or uri.hostname not in {"127.0.0.1", "localhost", "::1"}:
        config.update(ssl_ca=ca, ssl_verify_cert=True, ssl_verify_identity=True)
    return config


@contextmanager
def session(database):
    config = settings()
    if config["database"] != database:
        raise ValueError("The database changed. Reopen the source.")
    try:
        with closing(pymysql.connect(**config, connect_timeout=5, read_timeout=5,
                                     write_timeout=5, autocommit=True, local_infile=False)) as db:
            with db.cursor() as cursor:
                cursor.execute("SHOW GRANTS")
                grants = [r[0].upper().split(" ON ", 1)[0] for r in cursor.fetchall()]
                if not grants or any(g not in ("GRANT USAGE", "GRANT SELECT") for g in grants):
                    raise ValueError("Use a MySQL reporting login with direct SELECT privileges only.")
                cursor.execute("SET SESSION max_execution_time=2000")
                cursor.execute("SET SESSION time_zone='+00:00'")
                cursor.execute("START TRANSACTION READ ONLY")
                try:
                    yield cursor
                finally:
                    db.rollback()
    except (pymysql.MySQLError, OSError):
        raise ValueError("MySQL request failed. Check connection settings, grants and query limits.") from None


def discover():
    database = settings()["database"]
    with session(database) as cur:
        cur.execute("""
            SELECT c.TABLE_NAME, c.COLUMN_NAME, c.DATA_TYPE, c.COLUMN_KEY='PRI'
            FROM information_schema.COLUMNS c
            JOIN information_schema.TABLES t
              ON t.TABLE_SCHEMA=c.TABLE_SCHEMA AND t.TABLE_NAME=c.TABLE_NAME
            WHERE c.TABLE_SCHEMA=DATABASE() AND t.TABLE_TYPE='BASE TABLE'
              AND FIND_IN_SET('select', LOWER(c.PRIVILEGES)) > 0
            ORDER BY c.TABLE_NAME, c.ORDINAL_POSITION
        """)
        columns = cur.fetchall()
        cur.execute("""
            SELECT TABLE_NAME, COLUMN_NAME, REFERENCED_TABLE_NAME, REFERENCED_COLUMN_NAME
            FROM information_schema.KEY_COLUMN_USAGE
            WHERE TABLE_SCHEMA=DATABASE() AND REFERENCED_TABLE_SCHEMA=DATABASE()
            ORDER BY TABLE_NAME, CONSTRAINT_NAME, ORDINAL_POSITION
        """)
        return database, catalog_from_rows(columns, cur.fetchall())


def execute(sql, database, allowed):
    statement = reviewed_sql(sql, "mysql", database, allowed)
    with session(database) as cur:
        try:
            cur.execute(statement)
        except pymysql.MySQLError as error:
            if error.args and error.args[0] in {1052, 1054, 1055}:
                raise CorrectableQueryError("Check column names, aliases and grouping.") from None
            raise
        return results(cur)
