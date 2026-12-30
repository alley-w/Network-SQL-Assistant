"""Retry only a recognized query mistake, without sending raw database diagnostics."""
import re
from itertools import combinations

from network_sql.catalog import link_graph, quote, shortest_path, tokens


class CorrectableQueryError(ValueError):
    """A database error for which a different SELECT may resolve the problem."""

    def __init__(self, hint, *, column_exists=False):
        super().__init__(hint)
        self.column_exists = column_exists


def is_select(sql):
    return bool(re.match(r"\s*(SELECT|WITH)\b", sql, re.I))


def _identifier(name):
    return name if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) else quote(name)


def _qualified(table, column):
    return f"{_identifier(table)}.{_identifier(column)}"


def _keys(catalog, left, right):
    return [f"{_qualified(table, column)} = {_qualified(target, key)}"
            for table, other in ((left, right), (right, left))
            for column, target, key in catalog[table].links if target == other]


def _join_steps(catalog, path):
    return "; ".join(" or ".join(_keys(catalog, *pair)) for pair in zip(path, path[1:]))


def _similar_columns(catalog, name):
    """Schema columns sharing a word with an unknown name; ID suffixes alone say nothing."""
    words = set(tokens(name)) - {"id"}
    scores = {(table, column): len(words & set(tokens(table) + tokens(column)))
              for table, info in catalog.items() for column, *_ in info.columns if words & set(tokens(column))}
    return sorted(key for key, score in scores.items() if score == max(scores.values()))[:5]


def _table_named(catalog, qualifier, sql):
    """The listed table behind a table name or alias, or None when that is unclear."""
    alias = re.escape(qualifier)
    found = [t for t in catalog if t.casefold() == qualifier.casefold()] or [
        t for t in catalog if re.search(rf"(?<!\w){re.escape(t)}[\"`\]]?\s+(?:AS\s+)?[\"`\[]?{alias}(?!\w)", sql, re.I)]
    return found[0] if len(found) == 1 else None


def query_error(diagnostic, catalog, sql):
    """Turn an engine message into advice built only from the selected schema.

    The provider already received this schema. The message itself can repeat a
    literal from the query, so unrecognized names are never passed along.
    """
    if diagnostic.startswith("no such table:"):
        return CorrectableQueryError(
            "A table is missing. Use only these tables: " + ", ".join(_identifier(t) for t in sorted(catalog)) + ".")
    if diagnostic.startswith("ambiguous column name:"):
        return CorrectableQueryError("Qualify ambiguous column names.")
    name = diagnostic.partition(":")[2].strip()
    owners = {}
    # Try the whole name first, because a quoted column can itself contain a dot.
    for candidate in (name, name.rpartition(".")[2]):
        wanted = candidate.strip('"`[]').casefold()
        owners = owners or {table: column for table, info in sorted(catalog.items())
                            for column, *_ in info.columns if column.casefold() == wanted}
    if not owners:
        hint = "A selected or filtered column is not in the listed tables. Check names, aliases and text quoting."
        similar = _similar_columns(catalog, name.rpartition(".")[2])
        if similar:
            hint += " Similar columns: " + ", ".join(_qualified(*key) for key in similar) + "."
        return CorrectableQueryError(hint)
    used = [t for t in sorted(catalog) if re.search(rf"(?<!\w){re.escape(t)}(?!\w)", sql, re.I)]
    graph = link_graph(catalog)
    paths = {table: shortest_path(graph, used, table) for table in owners}
    nearest = min((len(path) for path in paths.values() if path), default=None)
    chosen = [table for table in owners if nearest is None or (paths[table] and len(paths[table]) == nearest)]
    holder = _table_named(catalog, name.rpartition(".")[0].strip('"`[]'), sql) if "." in name else None
    for table in chosen:
        for column, target, key in catalog[table].links:
            if target == holder and column == owners[table]:
                return CorrectableQueryError(
                    f"{_identifier(holder)} has no {_identifier(column)} column. Use {_qualified(holder, key)}, "
                    f"as in {_qualified(table, column)} = {_qualified(holder, key)}.", column_exists=True)
    hint = "A column is not available from the table or alias used. " + " ".join(
        f"{_identifier(owners[table])} is a column of {_identifier(table)}." for table in chosen)
    if nearest == 1:
        hint += " Qualify it with that table's alias in the same SELECT."
        keys = [key for pair in combinations(used, 2) for key in _keys(catalog, *pair)]
        if keys:
            hint += " Keys between the tables used: " + "; ".join(keys) + "."
    elif nearest:
        hint += " Join on " + ", or on ".join(_join_steps(catalog, paths[table]) for table in chosen) + "."
    return CorrectableQueryError(hint, column_exists=True)


def correction_prompt(messages, sql, error):
    if not isinstance(error, CorrectableQueryError):
        raise ValueError("This failure cannot be retried.")
    if not is_select(sql):
        raise ValueError("Only SELECT statements can be corrected.")
    # Offering a refusal when the column exists invites one for an answerable question.
    ending = "Return only the corrected SELECT, without Markdown." if error.column_exists else (
        "Return one SELECT without Markdown or return UNSUPPORTED if the schema cannot answer the question.")
    return [*messages, {"role": "assistant", "content": sql},
            {"role": "user", "content": (
                f"The previous SELECT failed. {error} Correct it within the same schema and "
                f"preserve the original question. {ending}"
            )}]
