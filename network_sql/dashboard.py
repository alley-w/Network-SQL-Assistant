"""Explore recorded monitoring values with explicit UTC filtering."""
from datetime import datetime, timedelta

import pandas as pd
import altair as alt
import streamlit as st

from network_sql import monitoring
from network_sql.exports import csv_text
from network_sql.datasets import current_database, current_caption


def overview():
    path = current_database()
    st.title('Monitoring overview')
    st.write('Explore CPU and memory records by site, device, and UTC date.')
    st.caption(current_caption())
    inventory = monitoring.inventory(path)
    rows = [dict(zip(inventory['columns'], row)) for row in inventory['rows']]
    if inventory['truncated']:
        st.warning('Filter choices show the first 100 devices. The all-devices summary still includes the full dataset.')
    sites = {row['site_id']: row['site'] for row in rows}
    if st.session_state.get('overview_site', 0) not in [0, *sites]:
        st.session_state.overview_site = 0
    site = st.selectbox('Site', [0, *sites], format_func=lambda value: sites[value] if value else 'All sites', key='overview_site')
    devices = {row['id']: row['hostname'] for row in rows if not site or row['site_id'] == site}
    if st.session_state.get('overview_device') not in [0, *devices]:
        st.session_state.overview_device = 0
    device = st.selectbox('Device', [0, *devices], format_func=lambda value: devices[value] if value else 'All devices', key='overview_device')
    bounds = monitoring.summary(path, site_id=site or None, device_id=device or None)
    if not bounds['records']:
        st.info('No monitoring records are available for this selection.')
        return
    first = datetime.strptime(bounds['first_record'], '%Y-%m-%d %H:%M:%S').date()
    last = datetime.strptime(bounds['last_record'], '%Y-%m-%d %H:%M:%S').date()
    chosen = st.date_input('UTC date range (inclusive)', value=(first, last), key='overview_dates')
    if len(chosen) != 2:
        st.info('Choose both a start date and an end date.')
        return
    try:
        start = chosen[0].strftime('%Y-%m-%d 00:00:00')
        end = (chosen[1] + timedelta(days=1)).strftime('%Y-%m-%d 00:00:00')
        threshold = st.slider('CPU threshold (%) — strictly above', 0, 100, 80, key='overview_threshold')
        values = monitoring.summary(path, site_id=site or None, device_id=device or None, start=start, end=end, threshold=threshold)
        history = monitoring.history(path, site_id=site or None, device_id=device or None, start=start, end=end)
    except (ValueError, OverflowError) as error:
        st.warning(str(error))
        return
    first_row = st.columns(2)
    second_row = st.columns(2)
    columns = [*first_row, *second_row]
    columns[0].metric('Recorded values', values['records'])
    columns[1].metric('Devices with records', values['devices'])
    columns[2].metric('Mean recorded CPU', f"{values['mean_cpu']:.2f}%" if values['mean_cpu'] is not None else '—')
    columns[3].metric(f'Records above {threshold}% CPU', values['high_cpu_records'])
    st.caption('Means are unweighted across recorded rows. Threshold counts are records, not incidents or outage minutes.')
    if not history['rows']:
        st.info('No records match this date range. This does not establish downtime.')
        return
    if history['truncated']:
        st.warning('Chart and table show the latest 100 records. Summary metrics above cover every matching record. Narrow the filters for a complete chart.')
    data = pd.DataFrame(history['rows'], columns=history['columns'])
    data['collected_at'] = pd.to_datetime(data['collected_at'], utc=True)
    data = data.sort_values(['collected_at', 'hostname'])
    metric = st.radio('Chart metric', ['CPU', 'Memory'], horizontal=True, key='overview_metric')
    column = 'cpu_pct' if metric == 'CPU' else 'memory_pct'
    chart = history_chart(data, column, metric)
    st.altair_chart(chart, width='stretch')
    st.caption('Timestamps are UTC. Lines connect recorded values; they do not show what happened between observations.')
    st.dataframe(data, hide_index=True)
    export = data.copy()
    export['collected_at'] = export['collected_at'].dt.strftime('%Y-%m-%d %H:%M:%S')
    st.download_button('Download displayed records', csv_text({'columns':list(export.columns), 'rows':export.values.tolist()}),
                       'monitoring-records-utc.csv', 'text/csv')
    st.caption('CSV contains only the displayed records; timestamps are UTC.')


def history_chart(data, column, label, unit="%", connect=True):
    """Use a UTC scale and a literal UTC tooltip, independent of browser timezone."""
    chart_data = data.copy()
    chart_data['recorded_utc'] = chart_data['collected_at'].dt.strftime('%Y-%m-%d %H:%M:%S UTC')
    base=alt.Chart(chart_data)
    marks=base.mark_line(point=True) if connect else base.mark_point(filled=True,size=55)
    return marks.encode(
        x=alt.X('collected_at:T', title='Recorded at (UTC)', scale=alt.Scale(type='utc')),
        y=alt.Y(f'{column}:Q', title=f'{label} ({unit})', scale=alt.Scale(domain=[0, 100]) if unit=='%' else alt.Scale(domainMin=0)),
        color=alt.Color('hostname:N', title='Device'),
        tooltip=[alt.Tooltip('recorded_utc:N', title='Recorded at (UTC)'),
                 alt.Tooltip('hostname:N', title='Device'),
                 alt.Tooltip(f'{column}:Q', title=f'{label} ({unit})')],
    ).properties(height=300)
