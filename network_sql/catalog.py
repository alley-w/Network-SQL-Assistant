"""Discover physical tables, rank schema metadata and include connecting join keys."""
from collections import Counter, deque
from dataclasses import dataclass
from math import log
import re
import sqlite3
from contextlib import closing
from pathlib import Path


def quote(name):
    return '"' + name.replace('"', '""') + '"'


@dataclass(frozen=True)
class Table:
    columns: tuple  # (column, type, primary key position)
    links: tuple   # (column, target table, target column)


def sqlite_catalog(path):
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        names = sorted(r[1] for r in db.execute("PRAGMA main.table_list")
                       if r[2] == "table" and not r[1].lower().startswith("sqlite_")
                       and r[1].lower() != "snapshot_metadata")
        columns = {t: tuple((r[1], r[2], r[5]) for r in db.execute(
            "SELECT * FROM pragma_table_info(?)", (t,))) for t in names}
        canonical = {t.lower(): t for t in names}
        result = {}
        for t in names:
            links = []
            for _, idx, target, col, key, *_ in db.execute(
                    "SELECT * FROM pragma_foreign_key_list(?)", (t,)):
                target = canonical.get(target.lower())
                if target is None:
                    continue
                if key is None:
                    key = next((c for c, _, pos in columns[target] if pos == idx + 1), None)
                if key:
                    links.append((col, target, key))
            result[t] = Table(columns[t], tuple(links))
        return result


def quote_for(name, dialect):
    if dialect == "mysql":
        return "`" + name.replace("`", "``") + "`"
    if dialect == "tsql":
        return "[" + name.replace("]", "]]") + "]"
    return quote(name)


def describe(catalog, tables, dialect="sqlite"):
    def identifier(name):
        return quote_for(name, dialect)

    lines = []
    for name in tables:
        info = catalog[name]
        cols = [f"{identifier(c)} {typ}" + (" [PK]" if pk else "")
                for c, typ, pk in info.columns]
        lines.append(f"{identifier(name)} (" + ", ".join(cols) + ")")
        for col, target, key in info.links:
            if target in tables:
                lines.append(f"  {identifier(name)}.{identifier(col)} = {identifier(target)}.{identifier(key)}")
    return "\n".join(lines)


def tokens(text):
    words = re.findall(r"[^\W_]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", text).casefold())
    return [w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words]


def link_graph(catalog):
    graph = {t: set() for t in catalog}
    for t, info in catalog.items():
        for _, target, _ in info.links:
            if target in graph:
                graph[t].add(target)
                graph[target].add(t)
    return graph


def shortest_path(graph, sources, target):
    """Tables from the nearest source through target, or None when no foreign keys connect them."""
    queue = deque([t] for t in sources)
    seen = set(sources)
    while queue:
        path = queue.popleft()
        if path[-1] == target:
            return path
        for other in sorted(graph[path[-1]] - seen):
            seen.add(other)
            queue.append(path + [other])
    return None


def retrieve(catalog, question, mode="graph", k=3, *, required=()):
    """Rank schema names and columns, optionally expanding along the shortest foreign-key paths."""
    if mode not in ("ranked", "graph", "lexical", "full", "semantic", "hybrid", "hybrid-graph"):
        raise ValueError("Unknown schema retrieval strategy.")
    if mode == "full" or len(catalog) <= k:
        return list(catalog)
    docs = {t: Counter(tokens(t) * 3 + [w for c, *_ in d.columns for w in tokens(c)])
            for t, d in catalog.items()}
    mean = sum(d.total() for d in docs.values()) / len(docs) or 1
    terms = set(tokens(question))
    idf = {w: log((len(docs) + 1) / (.5 + sum(w in d for d in docs.values()))) for w in terms}

    def score(t):
        d = docs[t]
        norm = 1.2 * (.25 + .75 * d.total() / mean)
        return sum(idf[w] * d[w] * 2.2 / (d[w] + norm) for w in terms)

    scores = {t: score(t) for t in catalog}
    if mode in ("semantic", "hybrid", "hybrid-graph"):
        from network_sql.semantic import similarities
        semantic = similarities(catalog, question)
        scale = max(scores.values()) or 1
        scores = semantic if mode == "semantic" else {
            t: .5 * semantic[t] + .5 * scores[t] / scale for t in catalog}
    ranked = sorted(catalog, key=lambda t: (-scores[t], t))
    seeds = [t for t in ranked[:k] if scores[t] > 0 or mode not in ("ranked", "graph")]
    seeds = list(dict.fromkeys([*required, *seeds]))
    if not seeds:
        # Do not silently select unrelated tables when names are business jargon.
        return list(catalog)
    if mode not in ("graph", "hybrid-graph"):
        return seeds
    graph = link_graph(catalog)
    selected = seeds[:1]
    for target in seeds[1:]:
        path = shortest_path(graph, selected, target)
        selected.extend([target] if path is None else path[1:])
    return selected
