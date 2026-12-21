"""Read exported CREATE TABLE definitions without connecting to a server."""
from pathlib import Path
import re

import sqlglot
from sqlglot import exp

from network_sql.catalog import Table


DIALECTS = {"mysql": "MySQL", "tsql": "SQL Server"}


def load_ddl(path, dialect):
    path = Path(path)
    if not path.is_file() or path.stat().st_size > 2_000_000:
        raise ValueError("Provide a UTF-8 table definition file up to 2 MB.")
    sql = path.read_text(encoding="utf-8-sig")
    if dialect == "tsql":
        sql = re.sub(r"(?im)^\s*GO\s*$", ";", sql)
    try:
        statements = sqlglot.parse(sql, read=dialect, error_level=sqlglot.ErrorLevel.RAISE)
    except (sqlglot.errors.SqlglotError, RecursionError):
        raise ValueError("Could not parse the supplied table definitions.") from None
    catalog = {}
    namespaces = set()
    for stmt in statements:
        if stmt is None or isinstance(stmt, exp.Semicolon):
            continue
        if (not isinstance(stmt, exp.Create) or stmt.kind != "TABLE"
                or not isinstance(stmt.this, exp.Schema) or stmt.expression):
            raise ValueError("Use only CREATE TABLE definitions. Exclude inserts, views and other statements.")
        table = stmt.this.this
        namespaces.add((table.catalog, table.db))
        if len(namespaces) > 1 or table.name in catalog:
            raise ValueError("Use one namespace and unique table names per file.")
        primary = {c.name for pk in stmt.find_all(exp.PrimaryKey) for c in pk.expressions}
        columns = []
        for col in stmt.this.expressions:
            if not isinstance(col, exp.ColumnDef):
                continue
            pk = col.name in primary or col.find(exp.PrimaryKeyColumnConstraint) is not None
            # Only type names are sent. Defaults, comments and enum values can contain data.
            kind = col.args.get("kind")
            typename = kind.this.value if kind and hasattr(kind.this, "value") else "UNKNOWN"
            columns.append((col.name, typename, int(pk)))
        if not columns:
            raise ValueError("Each exported table needs named columns.")
        links = []
        for ref in stmt.find_all(exp.Reference):
            if not isinstance(ref.this, exp.Schema):
                continue
            target = ref.this.this
            if (target.db and target.db != table.db) or target.catalog != table.catalog:
                raise ValueError("Cross-namespace foreign keys are not supported.")
            if isinstance(ref.parent, exp.ForeignKey):
                local = ref.parent.expressions
            else:
                column = ref.find_ancestor(exp.ColumnDef)
                if column is None:
                    raise ValueError("Unsupported foreign key definition.")
                local = [column]
            if len(local) != len(ref.this.expressions):
                raise ValueError("Foreign key column counts must match.")
            for src, dest in zip(local, ref.this.expressions):
                links.append((src.name, target.name, dest.name))
        catalog[table.name] = Table(tuple(columns), tuple(links))
    if not catalog:
        raise ValueError("No CREATE TABLE statements were found.")
    return catalog
