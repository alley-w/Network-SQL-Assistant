"""Read-only operational summaries with explicit alert and measurement semantics."""
from network_sql.executor import execute_query
from network_sql.monitoring import filters
from network_sql.source import read_only_connection
from contextlib import closing


def supports(path,*tables):
    with closing(read_only_connection(path)) as db:
        present={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    return set(tables)<=present


def alert_filters(severity=None,state='all',site_id=None,start=None,end=None):
    clauses,parameters=[],[]
    if severity is not None:
        if severity not in {'info','notice','warning','serious','critical'}:
            raise ValueError('Unknown alert severity.')
        clauses.append('r.severity=?');parameters.append(severity)
    states={'all':'1=1','open':'a.cleared_at IS NULL','unacknowledged':'a.cleared_at IS NULL AND a.acknowledged_at IS NULL',
            'acknowledged_open':'a.cleared_at IS NULL AND a.acknowledged_at IS NOT NULL','cleared':'a.cleared_at IS NOT NULL'}
    if state not in states:
        raise ValueError('Unknown alert state.')
    clauses.append(states[state])
    if site_id is not None:
        if type(site_id) is not int or site_id<=0: raise ValueError('Invalid site identifier.')
        clauses.append('d.site_id=?');parameters.append(site_id)
    date_where,date_parameters=filters(start=start,end=end)
    if date_where:
        clauses.append(date_where.removeprefix(' WHERE ').replace('m.collected_at','a.triggered_at'))
        parameters.extend(date_parameters)
    return ' WHERE '+' AND '.join(clauses),parameters


ALERT_JOIN=' FROM alert_occurrences a JOIN alert_definitions r ON r.id=a.alert_id JOIN devices d ON d.id=a.device_id '


def alert_summary(path,**options):
    where,params=alert_filters(**options)
    result=execute_query(path,'''SELECT COUNT(*) AS triggers,
        COALESCE(SUM(CASE WHEN a.cleared_at IS NULL THEN 1 ELSE 0 END),0) AS open_alerts,
        COALESCE(SUM(CASE WHEN a.cleared_at IS NULL AND a.acknowledged_at IS NULL THEN 1 ELSE 0 END),0) AS unacknowledged,
        COUNT(a.acknowledged_at) AS acknowledged_count,
        ROUND(AVG((julianday(a.acknowledged_at)-julianday(a.triggered_at))*1440),2) AS mean_ack_minutes'''+ALERT_JOIN+where,parameters=params)
    return dict(zip(result['columns'],result['rows'][0]))


def alerts(path,**options):
    where,params=alert_filters(**options)
    return execute_query(path,'''SELECT a.id,d.hostname,r.name AS alert,r.severity,a.triggered_at,a.acknowledged_at,a.cleared_at,
        CASE WHEN a.cleared_at IS NULL THEN ROUND((julianday(c.snapshot_at)-julianday(a.triggered_at))*1440,2) END AS open_age_minutes
        '''+ALERT_JOIN+' CROSS JOIN snapshot_context c '+where+' ORDER BY a.triggered_at DESC,a.id DESC',parameters=params)


def alert_trends(path,**options):
    where,params=alert_filters(**options)
    return execute_query(path,'SELECT date(a.triggered_at) AS utc_date,COUNT(*) AS triggers'+ALERT_JOIN+where+' GROUP BY date(a.triggered_at) ORDER BY utc_date',parameters=params)


def alert_window(path,occurrence_id):
    if type(occurrence_id) is not int or occurrence_id<=0: raise ValueError('Invalid occurrence identifier.')
    return execute_query(path,'''SELECT m.collected_at,m.response_ms,m.packet_loss_pct,c.cpu_pct,c.memory_pct
        FROM alert_occurrences a JOIN network_metrics m ON m.device_id=a.device_id
        LEFT JOIN device_metrics c ON c.device_id=m.device_id AND c.collected_at=m.collected_at
        WHERE a.id=? AND m.collected_at>=datetime(a.triggered_at,'-2 hours') AND m.collected_at<=datetime(a.triggered_at,'+1 hour')
        ORDER BY m.collected_at''',parameters=[occurrence_id])


def quality_summary(path,*,response_threshold=100,loss_threshold=5,**options):
    for value in (response_threshold,loss_threshold):
        if type(value) not in (int,float) or not 0<=value<=100000: raise ValueError('Invalid measurement threshold.')
    if loss_threshold>100: raise ValueError('Packet-loss threshold must be at most 100%.')
    where,params=filters(**options)
    result=execute_query(path,'''SELECT COUNT(*) AS records,COUNT(m.response_ms) AS response_records,
        ROUND(AVG(m.response_ms),2) AS mean_response_ms,ROUND(AVG(m.packet_loss_pct),2) AS mean_loss_pct,
        COALESCE(SUM(CASE WHEN m.response_ms>? THEN 1 ELSE 0 END),0) AS slow_records,
        COALESCE(SUM(CASE WHEN m.packet_loss_pct>? THEN 1 ELSE 0 END),0) AS loss_records,
        MIN(m.collected_at) AS first_record,MAX(m.collected_at) AS last_record
        FROM network_metrics m JOIN devices d ON d.id=m.device_id'''+where,parameters=[response_threshold,loss_threshold,*params])
    summary=dict(zip(result['columns'],result['rows'][0]))
    percentile_where=where+(' AND ' if where else ' WHERE ')+'m.response_ms IS NOT NULL'
    percentile=execute_query(path,"""WITH ranked AS (
        SELECT m.response_ms,ROW_NUMBER() OVER (ORDER BY m.response_ms) AS position,COUNT(*) OVER () AS total
        FROM network_metrics m JOIN devices d ON d.id=m.device_id"""+percentile_where+
        ') SELECT MIN(response_ms) FROM ranked WHERE position>=0.95*total',parameters=params)
    summary['p95_response_ms']=percentile['rows'][0][0]
    return summary


def quality_history(path,**options):
    where,params=filters(**options)
    return execute_query(path,'''SELECT m.collected_at,d.hostname,m.response_ms,m.packet_loss_pct
        FROM network_metrics m JOIN devices d ON d.id=m.device_id'''+where+' ORDER BY m.collected_at DESC,d.hostname',parameters=params)


def alert_rankings(path,dimension='rule',**options):
    if dimension not in {'rule','device'}: raise ValueError('Rank by rule or device.')
    label,identity=('r.name','r.id') if dimension=='rule' else ('d.hostname','d.id')
    where,params=alert_filters(**options)
    return execute_query(path,f'''SELECT {identity} AS id,{label} AS name,COUNT(*) AS triggers,
        COUNT(DISTINCT a.device_id) AS affected_devices,
        COALESCE(SUM(CASE WHEN a.cleared_at IS NULL THEN 1 ELSE 0 END),0) AS open_occurrences,
        COALESCE(SUM(CASE WHEN a.cleared_at IS NOT NULL AND unixepoch(a.cleared_at)-unixepoch(a.triggered_at)<=120 THEN 1 ELSE 0 END),0) AS cleared_within_two_minutes
        '''+ALERT_JOIN+where+f' GROUP BY {identity} ORDER BY triggers DESC,name,id',parameters=params)
