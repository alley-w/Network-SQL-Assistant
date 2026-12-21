"""PostgreSQL adapter for a dedicated, least-privilege reporting account."""
from contextlib import contextmanager
import os

import psycopg
import sqlglot
from sqlglot import exp
from sqlglot.optimizer.scope import traverse_scope

from network_sql.catalog import Table
from network_sql.repair import CorrectableQueryError

SAFE_FUNCTIONS = set("""
    abs avg cast ceil ceiling coalesce count current_date current_timestamp date_trunc
    extract floor lag lead length lower max min nullif rank dense_rank row_number
    round substring sum timestamp_trunc to_char upper date_part time_to_str
""".split())


@contextmanager
def session():
    try:
        with psycopg.connect(os.environ["ASSISTANT_POSTGRES_DSN"], connect_timeout=5) as db:
            db.execute("SET TRANSACTION READ ONLY")
            db.execute("SET LOCAL statement_timeout = '2s'")
            db.execute("SET LOCAL lock_timeout = '1s'")
            db.execute("SET LOCAL search_path = pg_catalog")
            db.execute("SET LOCAL TIME ZONE 'UTC'")
            if db.execute("SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname=current_user").fetchone()[0]:
                raise ValueError("Use a reporting role without superuser or BYPASSRLS privileges.")
            yield db
    except (psycopg.Error, KeyError) as error:
        # Never surface a DSN or server connection diagnostics to a browser.
        code = getattr(error, "sqlstate", None) or "connection"
        raise ValueError(f"PostgreSQL request failed ({code}). Check access, SQL and query limits.") from None


def postgres_catalog(schema):
    if not schema or schema.startswith("pg_") or schema == "information_schema":
        raise ValueError("Choose an application schema for PostgreSQL.")
    with session() as db:
        cols = db.execute("""
            SELECT c.relname, a.attname, format_type(a.atttypid,a.atttypmod),
                   coalesce(array_position(k.conkey, a.attnum),0)
            FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            JOIN pg_attribute a ON a.attrelid=c.oid
            LEFT JOIN pg_constraint k ON k.conrelid=c.oid AND k.contype='p'
            WHERE n.nspname=%s AND c.relkind IN ('r','p') AND a.attnum>0
              AND NOT a.attisdropped AND has_table_privilege(c.oid,'SELECT')
            ORDER BY c.relname, a.attnum
        """, (schema,)).fetchall()
        links = db.execute("""
            SELECT c.relname,a.attname,p.relname,b.attname
            FROM pg_constraint k
            JOIN pg_class c ON c.oid=k.conrelid
            JOIN pg_namespace n ON n.oid=c.relnamespace
            JOIN pg_class p ON p.oid=k.confrelid AND p.relnamespace=n.oid
            CROSS JOIN LATERAL unnest(k.conkey,k.confkey) AS pair(src,dst)
            JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum=pair.src
            JOIN pg_attribute b ON b.attrelid=p.oid AND b.attnum=pair.dst
            WHERE n.nspname=%s AND k.contype='f'
        """, (schema,)).fetchall()
    grouped = {}
    for t, col, typ, pk in cols:
        grouped.setdefault(t, []).append((col, typ, pk))
    edges = {t: [] for t in grouped}
    for t, col, target, key in links:
        if t in grouped and target in grouped:
            edges[t].append((col, target, key))
    return {t: Table(tuple(c), tuple(edges[t])) for t, c in grouped.items()}


def reviewed_sql(sql, schema, tables):
    if not sql.strip() or len(sql) > 20000 or sql.strip() == "UNSUPPORTED":
        raise ValueError("Expected a single SELECT of up to 20,000 characters.")
    try:
        queries = sqlglot.parse(sql, read="postgres")
        if len(queries) != 1 or not isinstance(queries[0], (exp.Select, exp.Union)):
            raise ValueError("Only one SELECT query is allowed.")
        tree = queries[0]
        for node in tree.walk():
            if isinstance(node, (exp.DML, exp.DDL, exp.Command, exp.Into, exp.Lock, exp.Dot)):
                raise ValueError("Only read-only analytical queries are allowed.")
            if isinstance(node, exp.Func):
                name = node.name if isinstance(node, exp.Anonymous) else node.sql_name()
                if name.lower() not in SAFE_FUNCTIONS:
                    raise ValueError("This PostgreSQL function is outside the reporting allowlist.")
        seen = set()
        for scope in traverse_scope(tree):
            for ref in scope.tables:
                seen.add(id(ref))
                if not isinstance(ref.this, exp.Identifier):
                    raise ValueError("Table functions are not supported.")
                if not ref.db and not ref.catalog and ref.name in scope.cte_sources:
                    continue
                name = ref.name if ref.this.quoted else ref.name.lower()
                if ref.catalog or (ref.db and ref.db != schema) or name not in tables:
                    raise ValueError("Query refers to a table outside the selected catalog.")
                ref.set("db", exp.to_identifier(schema, quoted=True))
        if not seen or any(id(t) not in seen for t in tree.find_all(exp.Table)):
            raise ValueError("Use a table from the selected catalog.")
        return tree.sql(dialect="postgres", comments=False)
    except (sqlglot.errors.SqlglotError, RecursionError):
        raise ValueError("Could not validate this PostgreSQL query.") from None


def execute_postgres(sql, schema, tables):
    statement = reviewed_sql(sql, schema, tables)
    with session() as db, db.cursor(name="assistant_report") as cursor:
        try:
            cursor.execute(statement)
        except (psycopg.errors.UndefinedColumn, psycopg.errors.AmbiguousColumn,
                psycopg.errors.GroupingError):
            raise CorrectableQueryError("Check column names, aliases and GROUP BY expressions.") from None
        columns = [col.name for col in cursor.description]
        if len(columns) > 50:
            raise ValueError("Select at most 50 columns.")
        rows = cursor.fetchmany(101)
        return {"columns": columns, "rows": [list(r) for r in rows[:100]], "truncated": len(rows) > 100}
