"""Choose the demo database or an explicitly configured local snapshot."""
import os
import sqlite3
from contextlib import closing
from pathlib import Path

from network_sql.database import seed
from network_sql.extensions import OPTIONAL_COLUMNS, timestamp

COLUMNS = {
    'sites': {'id', 'name'},
    'devices': {'id', 'hostname', 'site_id', 'device_type'},
    'device_metrics': {'device_id', 'collected_at', 'cpu_pct', 'memory_pct'},
}


def read_only_connection(path):
    return sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True)


def application_schema(db):
    tables = sorted({**COLUMNS, **OPTIONAL_COLUMNS})
    rows = db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name IN (" + ",".join("?" for _ in tables) + ") ORDER BY name", tables)
    return "\n\n".join(row[0] + ';' for row in rows)


def validate_schema(path):
    with closing(read_only_connection(path)) as db:
        for table, columns in {**COLUMNS, **OPTIONAL_COLUMNS}.items():
            kind = db.execute('SELECT type FROM sqlite_master WHERE name=?', (table,)).fetchone()
            if table in OPTIONAL_COLUMNS and kind is None:
                continue
            actual = {row[1] for row in db.execute(f'PRAGMA table_info({table})')}
            if kind != ('table',) or actual != columns:
                raise ValueError(f'Snapshot table {table} must have exactly these columns: {", ".join(sorted(columns))}')

        present={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        extensions=present & set(OPTIONAL_COLUMNS)
        if extensions:
            if 'snapshot_context' not in extensions or (('alert_definitions' in extensions)!=('alert_occurrences' in extensions)):
                raise ValueError('Operational snapshots need snapshot_context and complete alert table pairs.')
            context=db.execute('SELECT snapshot_at FROM snapshot_context').fetchall()
            if len(context)!=1: raise ValueError('Operational snapshots need exactly one snapshot timestamp.')
            timestamp(context[0][0])


def database_path():
    configured = os.environ.get('NETWORK_DB_PATH', '').strip()
    path = Path(configured or 'data/network.db')
    if configured:
        if not path.is_file():
            raise ValueError('NETWORK_DB_PATH does not point to an existing snapshot. Import one first.')
        validate_schema(path)
    else:
        seed(path)
    return path


def dataset_caption():
    if not os.environ.get('NETWORK_DB_PATH', '').strip():
        return 'Synthetic dataset · November 1–7, 2026 · All dates and timestamps are UTC'
    return describe_dataset(database_path())


def describe_dataset(path):
    from network_sql.metadata import read_metadata
    with closing(read_only_connection(path)) as db:
        metadata = read_metadata(db)
    source = 'SolarWinds Orion' if metadata['source'] == 'solarwinds_orion' else 'Imported snapshot'
    label = 'Simulated ' if metadata['simulated'] else ''
    metric = ' · Recorded interval averages' if metadata['metric_kind'] == 'interval_average' else ''
    return label + source + metric + ' · All timestamps are UTC'
