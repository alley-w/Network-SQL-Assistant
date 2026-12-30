"""Parameterized monitoring queries shared by the overview and its tests."""
from datetime import datetime

from network_sql.executor import execute_query


def filters(site_id=None, device_id=None, start=None, end=None):
    clauses, parameters = [], []
    for name, value in [('site_id', site_id), ('id', device_id)]:
        if value is not None:
            if type(value) is not int or value <= 0:
                raise ValueError('Site and device identifiers must be positive integers.')
            clauses.append(f'd.{name} = ?')
            parameters.append(value)
    for operator, value in [('>=', start), ('<', end)]:
        if value is not None:
            try:
                if not isinstance(value, str) or datetime.strptime(value, '%Y-%m-%d %H:%M:%S').strftime('%Y-%m-%d %H:%M:%S') != value:
                    raise ValueError
            except ValueError:
                raise ValueError('Date boundaries must be UTC timestamps in YYYY-MM-DD HH:MM:SS format.') from None
            clauses.append(f'm.collected_at {operator} ?')
            parameters.append(value)
    if start is not None and end is not None and start >= end:
        raise ValueError('Start timestamp must be before the exclusive end timestamp.')
    return (' WHERE ' + ' AND '.join(clauses) if clauses else ''), parameters


def summary(path, *, site_id=None, device_id=None, start=None, end=None, threshold=80):
    if type(threshold) not in (int, float) or not 0 <= threshold <= 100:
        raise ValueError('CPU threshold must be a percentage from 0 to 100.')
    where, parameters = filters(site_id, device_id, start, end)
    result = execute_query(path, '''SELECT COUNT(*) AS records, COUNT(DISTINCT d.id) AS devices,
        ROUND(AVG(m.cpu_pct), 2) AS mean_cpu, ROUND(AVG(m.memory_pct), 2) AS mean_memory,
        COALESCE(SUM(CASE WHEN m.cpu_pct > ? THEN 1 ELSE 0 END), 0) AS high_cpu_records,
        MIN(m.collected_at) AS first_record, MAX(m.collected_at) AS last_record
        FROM device_metrics m JOIN devices d ON d.id = m.device_id''' + where,
        parameters=[threshold, *parameters])
    return dict(zip(result['columns'], result['rows'][0]))


def history(path, *, site_id=None, device_id=None, start=None, end=None):
    where, parameters = filters(site_id, device_id, start, end)
    return execute_query(path, '''SELECT m.collected_at, d.hostname, m.cpu_pct, m.memory_pct
        FROM device_metrics m JOIN devices d ON d.id = m.device_id''' + where +
        ' ORDER BY m.collected_at DESC, d.hostname', parameters=parameters)


def inventory(path):
    return execute_query(path, '''SELECT d.id, d.hostname, s.id AS site_id, s.name AS site
        FROM devices d JOIN sites s ON s.id=d.site_id ORDER BY s.name, d.hostname''')
