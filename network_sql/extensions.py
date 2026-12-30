"""Optional operational snapshot tables with explicit time and lifecycle semantics."""
import math
from datetime import datetime

OPTIONAL_COLUMNS = {
    'snapshot_context': {'snapshot_at'},
    'network_metrics': {'device_id','collected_at','response_ms','packet_loss_pct'},
    'alert_definitions': {'id','name','severity'},
    'alert_occurrences': {'id','alert_id','device_id','triggered_at','acknowledged_at','cleared_at'},
}
DDL = {
    'snapshot_context': 'CREATE TABLE snapshot_context (snapshot_at TEXT NOT NULL)',
    'network_metrics': '''CREATE TABLE network_metrics (
        device_id INTEGER NOT NULL REFERENCES devices(id), collected_at TEXT NOT NULL,
        response_ms REAL CHECK(response_ms >= 0), packet_loss_pct REAL NOT NULL CHECK(packet_loss_pct BETWEEN 0 AND 100),
        PRIMARY KEY(device_id,collected_at))''',
    'alert_definitions': '''CREATE TABLE alert_definitions (id INTEGER PRIMARY KEY, name TEXT NOT NULL,
        severity TEXT NOT NULL CHECK(severity IN ('info','notice','warning','serious','critical')))''',
    'alert_occurrences': '''CREATE TABLE alert_occurrences (
        id INTEGER PRIMARY KEY, alert_id INTEGER NOT NULL REFERENCES alert_definitions(id),
        device_id INTEGER NOT NULL REFERENCES devices(id), triggered_at TEXT NOT NULL,
        acknowledged_at TEXT, cleared_at TEXT,
        CHECK(acknowledged_at IS NULL OR acknowledged_at >= triggered_at),
        CHECK(cleared_at IS NULL OR cleared_at >= triggered_at),
        CHECK(acknowledged_at IS NULL OR cleared_at IS NULL OR acknowledged_at <= cleared_at))''',
}


def timestamp(value):
    try:
        if not isinstance(value,str) or datetime.strptime(value,'%Y-%m-%d %H:%M:%S').strftime('%Y-%m-%d %H:%M:%S') != value:
            raise ValueError
    except ValueError:
        raise ValueError('Operational timestamps must be UTC text: YYYY-MM-DD HH:MM:SS.') from None
    return value


def validate_extensions(payload):
    present=set(payload)&set(OPTIONAL_COLUMNS)
    if present and 'snapshot_context' not in present:
        raise ValueError('Operational tables require snapshot_context with an explicit snapshot_at timestamp.')
    if ('alert_occurrences' in present) != ('alert_definitions' in present):
        raise ValueError('Alert definitions and occurrences must be supplied together, even when empty.')
    for table in present:
        rows=payload[table]
        if not isinstance(rows,list) or any(not isinstance(row,dict) or set(row)!=OPTIONAL_COLUMNS[table] for row in rows):
            raise ValueError(f'{table} must be an array of records with exactly the documented fields.')
    if not present:
        return
    if len(payload['snapshot_context'])!=1:
        raise ValueError('Exactly one snapshot_context record is required.')
    as_of=timestamp(payload['snapshot_context'][0]['snapshot_at'])
    for row in payload.get('device_metrics',[]):
        if isinstance(row,dict) and timestamp(row.get('collected_at'))>as_of:
            raise ValueError('CPU/memory history extends past the snapshot timestamp.')
    for table in present:
        for row in payload[table]:
            for key,value in row.items():
                if key in {'id','alert_id','device_id'}:
                    if type(value) is not int or not 0<value<=9223372036854775807:
                        raise ValueError(f'{table}.{key} must be a positive integer.')
                elif key.endswith('_at'):
                    if value is None and key in {'acknowledged_at','cleared_at'}:
                        continue
                    if timestamp(value)>as_of:
                        raise ValueError(f'{table}.{key} is after the snapshot timestamp.')
                elif key in {'response_ms','packet_loss_pct'}:
                    if value is None and key=='response_ms':
                        continue
                    if type(value) not in (int,float) or value<0 or (type(value) is int and value>9223372036854775807) or not math.isfinite(value) or (key=='packet_loss_pct' and value>100):
                        raise ValueError(f'Invalid {table}.{key}; use nonnegative finite measurements, with loss at most 100%.')
                elif key=='severity' and (not isinstance(value,str) or value not in {'info','notice','warning','serious','critical'}):
                    raise ValueError('Alert severity must be info, notice, warning, serious, or critical.')
                elif key=='name' and (not isinstance(value,str) or not value.strip() or len(value)>200):
                    raise ValueError('Alert names must be nonempty text of at most 200 characters.')
            if table=='network_metrics' and row['packet_loss_pct']==100 and row['response_ms'] is not None:
                raise ValueError('A 100% packet-loss record must have null response_ms, not zero latency.')


def install_extensions(db,payload):
    for table,columns in OPTIONAL_COLUMNS.items():
        if table not in payload:
            continue
        db.execute(DDL[table])
        ordered=sorted(columns)
        db.executemany(f'INSERT INTO {table} ({", ".join(ordered)}) VALUES ({", ".join("?" for _ in ordered)})',
                       [[row[column] for column in ordered] for row in payload[table]])
