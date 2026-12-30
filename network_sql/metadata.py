"""Dataset provenance and metric meaning, separate from queryable data."""
import sqlite3
import re

METRIC_NOTES = {
    'interval_average': 'CPU and memory values are interval averages, not instantaneous readings or maxima. Interval durations are unavailable. Do not infer true instantaneous peaks, outage durations, or time-weighted averages from these rows.',
    'unknown': 'Metric aggregation and interval durations are unspecified. Report recorded values only; do not infer instantaneous peaks, durations, or time-weighted averages.',
}



def validate_provenance(value):
    if not isinstance(value, dict) or set(value) != {'source', 'simulated', 'metric_kind'}:
        raise ValueError('Provenance needs source, simulated, and metric_kind fields.')
    if not isinstance(value['source'], str) or not re.fullmatch(r'[a-z][a-z0-9_]{0,79}', value['source']):
        raise ValueError('Provenance source must be a short lowercase adapter identifier.')
    if type(value['simulated']) is not bool or not isinstance(value['metric_kind'], str) or value['metric_kind'] not in METRIC_NOTES:
        raise ValueError('Provenance needs a simulation flag and a supported metric meaning.')
    return dict(value)

def read_metadata(db):
    exists = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='snapshot_metadata'").fetchone()
    if not exists:
        return {'source': 'legacy', 'simulated': False, 'metric_kind': 'unknown'}
    try:
        row = db.execute('SELECT source, simulated, metric_kind FROM snapshot_metadata').fetchone()
    except sqlite3.Error:
        return {'source': 'legacy', 'simulated': False, 'metric_kind': 'unknown'}
    try:
        if row is None or row[1] not in (0, 1):
            raise ValueError
        return validate_provenance({'source': row[0], 'simulated': bool(row[1]), 'metric_kind': row[2]})
    except (ValueError, TypeError):
        return {'source': 'legacy', 'simulated': False, 'metric_kind': 'unknown'}
