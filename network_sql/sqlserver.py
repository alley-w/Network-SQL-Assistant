"""SQL Server reporting through ODBC with an explicit schema and restricted login."""
from contextlib import closing, contextmanager
import os

import pyodbc

from network_sql.repair import CorrectableQueryError
from network_sql.reporting import catalog_from_rows, results, reviewed_sql


@contextmanager
def session():
    dsn = os.getenv("ASSISTANT_TSQL_ODBC", "").strip()
    if not dsn:
        raise ValueError("Set ASSISTANT_TSQL_ODBC to a reporting connection string.")
    try:
        with closing(pyodbc.connect(dsn, timeout=5, autocommit=False)) as db:
            db.timeout = 2
            try:
                with closing(db.cursor()) as cur:
                    cur.execute("SET LOCK_TIMEOUT 1000")
                    cur.execute("SELECT IS_MEMBER('db_owner'), IS_MEMBER('db_datawriter'), "
                                "HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', 'CONTROL')")
                    if any(cur.fetchone()):
                        raise ValueError("Use a SQL Server reporting user without owner or writer rights.")
                    yield cur
            finally:
                db.rollback()
    except pyodbc.Error:
        raise ValueError("SQL Server request failed. Check the driver, access and query limits.") from None


def discover():
    schema = os.environ.get("ASSISTANT_TSQL_SCHEMA") or "dbo"
    if schema.casefold() in {"sys", "information_schema"}:
        raise ValueError("Choose an application schema.")
    with session() as cur:
        cur.execute("""
            SELECT t.name, c.name, TYPE_NAME(c.user_type_id), COALESCE(k.key_ordinal, 0)
            FROM sys.tables t JOIN sys.schemas s ON s.schema_id=t.schema_id
            JOIN sys.columns c ON c.object_id=t.object_id
            LEFT JOIN sys.indexes i ON i.object_id=t.object_id AND i.is_primary_key=1
            LEFT JOIN sys.index_columns k ON k.object_id=t.object_id
              AND k.index_id=i.index_id AND k.column_id=c.column_id
            WHERE s.name=? AND t.is_ms_shipped=0 AND c.is_hidden=0
              AND HAS_PERMS_BY_NAME(QUOTENAME(s.name)+'.'+QUOTENAME(t.name),'OBJECT','SELECT')=1
            ORDER BY t.name,c.column_id
        """, schema)
        columns = cur.fetchall()
        cur.execute("""
            SELECT t.name, c.name, p.name, b.name
            FROM sys.foreign_key_columns f
            JOIN sys.tables t ON t.object_id=f.parent_object_id
            JOIN sys.schemas s ON s.schema_id=t.schema_id
            JOIN sys.tables p ON p.object_id=f.referenced_object_id AND p.schema_id=t.schema_id
            JOIN sys.columns c ON c.object_id=t.object_id AND c.column_id=f.parent_column_id
            JOIN sys.columns b ON b.object_id=p.object_id AND b.column_id=f.referenced_column_id
            WHERE s.name=? ORDER BY t.name, f.constraint_object_id, f.constraint_column_id
        """, schema)
        return schema, catalog_from_rows(columns, cur.fetchall())


def execute(sql, schema, allowed):
    statement = reviewed_sql(sql, "tsql", schema, allowed)
    with session() as cur:
        # ApplicationIntent=ReadOnly alone is a routing hint. Require actual
        # reporting permissions, including when a role was changed after discovery.
        for table in sorted(allowed):
            cur.execute("""
                SELECT COUNT(*) FROM sys.fn_my_permissions(QUOTENAME(?) + '.' + QUOTENAME(?), 'OBJECT')
                WHERE permission_name IN ('INSERT','UPDATE','DELETE','ALTER','CONTROL','TAKE OWNERSHIP')
            """, schema, table)
            if cur.fetchone()[0]:
                raise ValueError("SQL Server reporting user has write access to a selected table.")
        cur.execute("SET ROWCOUNT 101")
        try:
            cur.execute(statement)
            return results(cur)
        except pyodbc.Error as error:
            if error.args and error.args[0] == "42S22":
                raise CorrectableQueryError("Check the column names and aliases.") from None
            raise
