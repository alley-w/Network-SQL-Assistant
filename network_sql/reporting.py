"""Shared SELECT policy and result handling for live MySQL and SQL Server."""
from collections import defaultdict

import sqlglot
from sqlglot import exp
from sqlglot.optimizer.scope import traverse_scope

from network_sql.catalog import Table


# Deliberately small reporting grammar. Refuse unfamiliar constructs instead of
# emitting the original text when the parser cannot represent a statement.
NODES = set("""
    select union with cte subquery from join table tablealias identifier column star
    distinct alias literal null boolean paren tuple group having order ordered limit
    offset fetch limitoptions where and or not is in exists between like eq neq gt
    gte lt lte add sub mul div mod neg case window windowspec partition var
    datatype datatypeparam
""".split())
FUNCTIONS = set("""
    count avg sum min max abs round floor ceil coalesce nullif if case
    cast try_cast year month day date date_trunc timestamp_trunc lower upper
    length substring concat trim row_number rank dense_rank lag lead exists
""".split())


def reviewed_sql(sql, dialect, namespace, allowed):
    if dialect not in ("mysql", "tsql") or not namespace:
        raise ValueError("Invalid reporting source.")
    if not isinstance(sql, str) or not sql.strip() or len(sql) > 20000:
        raise ValueError("Expected SQL text between 1 and 20,000 characters.")
    if sql.strip() == "UNSUPPORTED":
        raise ValueError("This question cannot be answered from the current schema.")
    try:
        statements = sqlglot.parse(sql, read=dialect)
        if len(statements) != 1 or not isinstance(statements[0], (exp.Select, exp.Union)):
            raise ValueError("Only one reporting SELECT is allowed.")
        tree = statements[0]
        for node in tree.walk():
            if isinstance(node, exp.Func):
                name = node.name if isinstance(node, exp.Anonymous) else node.sql_name()
                if name.lower() not in FUNCTIONS:
                    raise ValueError("Function outside the reporting allowlist.")
            elif node.key not in NODES:
                raise ValueError("Unsupported reporting SQL expression.")
            if isinstance(node, exp.With) and node.args.get("recursive"):
                raise ValueError("Recursive CTEs are unavailable.")
            if isinstance(node, exp.Column) and (node.db or node.catalog):
                raise ValueError("Use only unqualified columns or table aliases.")
        visited = set()
        physical = set()
        for scope in traverse_scope(tree):
            for table in scope.tables:
                visited.add(id(table))
                if not isinstance(table.this, exp.Identifier):
                    raise ValueError("Table functions are unavailable.")
                if not table.db and not table.catalog and table.name in scope.cte_sources:
                    continue
                if table.catalog or (table.db and table.db != namespace) or table.name not in allowed:
                    raise ValueError("Query refers to a table outside the selected catalog.")
                physical.add(table.name)
                table.set("db", exp.to_identifier(namespace, quoted=True))
        if not physical or any(id(t) not in visited for t in tree.find_all(exp.Table)):
            raise ValueError("Use a table from the retrieved schema.")
        # MySQL buffers the response. Bound the result before sending it.
        # SQL Server uses SET ROWCOUNT, which also covers UNION and OFFSET.
        if dialect == "mysql":
            limit = tree.args.get("limit")
            if limit is None:
                tree = tree.limit(101)
            elif not isinstance(limit.expression, exp.Literal) or not limit.expression.is_int:
                raise ValueError("Use a fixed integer row limit.")
            elif int(limit.expression.this) > 101:
                tree = tree.limit(101)
        return tree.sql(dialect=dialect, identify=True, comments=False,
                        unsupported_level=sqlglot.ErrorLevel.RAISE)
    except (sqlglot.errors.SqlglotError, RecursionError):
        raise ValueError("Could not validate the generated reporting SQL.") from None


def catalog_from_rows(columns, links):
    grouped, edges = defaultdict(list), defaultdict(list)
    for table, name, typ, primary in columns:
        grouped[table].append((name, typ, int(primary or 0)))
    for table, col, target, key in links:
        if table in grouped and target in grouped:
            edges[table].append((col, target, key))
    return {name: Table(tuple(cols), tuple(edges[name])) for name, cols in grouped.items()}


def results(cursor):
    if not cursor.description or len(cursor.description) > 50:
        raise ValueError("Expected a result with at most 50 columns.")
    columns = [col[0] for col in cursor.description]
    rows = cursor.fetchmany(101)
    return {"columns": columns, "rows": [list(r) for r in rows[:100]], "truncated": len(rows) > 100}
