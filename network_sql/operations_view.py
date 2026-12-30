"""Operational investigation pages; alerts are observations, not root-cause findings."""
from datetime import datetime,timedelta
import pandas as pd
import streamlit as st
from network_sql import operations_reporting as queries
from network_sql.monitoring import inventory
from network_sql.datasets import current_database,current_caption
from network_sql.exports import csv_text
from network_sql.dashboard import history_chart
from network_sql.executor import execute_query


def frame(result):
    return pd.DataFrame(result['rows'],columns=result['columns'])


def site_selection(path,key):
    result=execute_query(path,'SELECT id,name FROM sites ORDER BY name')
    choices=dict(result['rows'])
    if result['truncated']: st.warning('Site choices show the first 100 sites; All sites includes the full dataset.')
    if st.session_state.get(key,0) not in [0,*choices]: st.session_state[key]=0
    value=st.selectbox('Site',[0,*choices],format_func=lambda v:choices[v] if v else 'All sites',key=key)
    return value or None


def alert_analysis():
    path=current_database()
    st.title('Alert analysis')
    st.caption(current_caption())
    if not queries.supports(path,'alert_definitions','alert_occurrences','snapshot_context'):
        st.info('This dataset has no alert lifecycle export. Select SolarWinds operations demo, or import an operational snapshot.')
        return
    as_of=execute_query(path,'SELECT snapshot_at FROM snapshot_context')['rows'][0][0]
    st.write(f'Alert state as of {as_of} UTC. This is a saved snapshot, not a live alarm feed.')
    site=site_selection(path,'ops_site')
    severity=st.selectbox('Severity',['all','critical','serious','warning','notice','info'],key='ops_severity')
    states={'All occurrences':'all','Open':'open','Open and unacknowledged':'unacknowledged','Acknowledged and open':'acknowledged_open','Cleared':'cleared'}
    state=st.selectbox('State',list(states),key='ops_state')
    limits=execute_query(path,'SELECT MIN(triggered_at),MAX(triggered_at) FROM alert_occurrences')['rows'][0]
    date_options={}
    if limits[0] is not None:
        first,last=(datetime.strptime(value,'%Y-%m-%d %H:%M:%S').date() for value in limits)
        dates=st.date_input('Trigger UTC date range (inclusive)',value=(first,last),key='ops_dates')
        if len(dates)!=2:
            st.info('Choose both trigger dates.');return
        try:
            date_options=dict(start=dates[0].strftime('%Y-%m-%d 00:00:00'),end=(dates[1]+timedelta(days=1)).strftime('%Y-%m-%d 00:00:00'))
        except OverflowError:
            st.warning('Choose an end date before December 31, 9999.');return
    st.caption('The date range selects occurrences by trigger time. Their lifecycle state remains as of the snapshot timestamp.')
    options=dict(site_id=site,severity=None if severity=='all' else severity,state=states[state],**date_options)
    summary=queries.alert_summary(path,**options)
    a,b=st.columns(2);c,d=st.columns(2)
    a.metric('Trigger occurrences',summary['triggers'])
    b.metric('Open at snapshot',summary['open_alerts'])
    c.metric('Open, unacknowledged',summary['unacknowledged'])
    d.metric('Mean observed acknowledgment',f"{summary['mean_ack_minutes']:.2f} min" if summary['mean_ack_minutes'] is not None else '—')
    st.caption(f"Acknowledgment mean uses {summary['acknowledged_count']} acknowledged occurrences only. Unacknowledged alerts are excluded, not assigned a zero delay.")
    st.info('Acknowledgment is not clearance. A cleared alert does not establish outage recovery. Repeated triggers indicate alert activity, not a proven fault or root cause.')
    result=queries.alerts(path,**options)
    if not result['rows']:
        st.info('No alert occurrences match these filters.')
        return
    history_tab,noise_tab,context_tab=st.tabs(['Occurrences','Repeated activity','Measurements'])
    with history_tab:
        trends=queries.alert_trends(path,**options)
        if trends['rows']:
            st.subheader('Triggers by UTC date')
            st.altair_chart(trigger_chart(frame(trends)),width='stretch')
            if trends['truncated']: st.warning('The chart shows the first 100 matching UTC dates. Summary metrics cover the full selected range.')
            st.caption('Dates without a bar have no exported matching trigger record; this is not a guarantee of complete monitoring coverage.')
        if result['truncated']: st.warning('The table and investigation choices show the latest 100 matching occurrences. Summary metrics cover all matching occurrences.')
        st.subheader('Occurrence history')
        st.dataframe(frame(result).rename(columns={'id':'Occurrence','hostname':'Device','alert':'Alert rule','severity':'Severity','triggered_at':'Triggered (UTC)','acknowledged_at':'Acknowledged (UTC)','cleared_at':'Cleared (UTC)','open_age_minutes':'Open age (min)'}),hide_index=True)
        st.download_button('Download displayed alerts',csv_text(result),'alert-occurrences-utc.csv','text/csv')
    with noise_tab:
        dimension=st.radio('Rank repeated activity by',['Alert rule','Device'],horizontal=True,key='ops_rank')
        ranks=queries.alert_rankings(path,'rule' if dimension=='Alert rule' else 'device',**options)
        st.caption('Counts respect the selected site, severity, and state. Short clearances are observed alert lifetimes, not proof of flapping or outage recovery.')
        ranked_frame=frame(ranks).drop(columns=['id']).rename(columns={'name':dimension,'triggers':'Triggers','affected_devices':'Affected devices','open_occurrences':'Open','cleared_within_two_minutes':'Cleared ≤2 min'})
        st.dataframe(ranked_frame,hide_index=True)
        if ranks['truncated']: st.warning('Showing the top 100 ranked groups; ordering is deterministic.')
        st.download_button('Download displayed activity ranking',csv_text({'columns':list(ranked_frame.columns),'rows':ranked_frame.values.tolist()}),'alert-activity-ranking.csv','text/csv')
    with context_tab:
        if not queries.supports(path,'network_metrics'):
            st.info('No network-quality measurements were exported for this dataset.')
        else:
            st.subheader('Measurements around a trigger')
            choices={row[0]:f"#{row[0]} · {row[1]} · {row[2]} · {row[4]} UTC" for row in result['rows']}
            if st.session_state.get('ops_occurrence') not in choices: st.session_state.ops_occurrence=next(iter(choices))
            occurrence=st.selectbox('Alert occurrence',list(choices),format_func=choices.get,key='ops_occurrence')
            window=queries.alert_window(path,occurrence)
            st.caption('Window: two hours before through one hour after the trigger, inclusive. CPU/memory are joined only at identical timestamps. This view shows temporal association, not causation.')
            if window['rows']:
                st.dataframe(frame(window).rename(columns={'collected_at':'Recorded (UTC)','response_ms':'Response (ms)','packet_loss_pct':'Loss (%)','cpu_pct':'CPU (%)','memory_pct':'Memory (%)'}),hide_index=True)
                if window['truncated']: st.warning('Showing the first 100 records in this investigation window.')
            else:
                st.info('No network-quality measurements were exported in this window. Do not infer recovery, downtime, or cause from their absence.')


def network_quality():
    path=current_database()
    st.title('Network quality')
    st.write('Analyze recorded response times and packet loss by site, device, and UTC date.')
    st.caption(current_caption())
    if not queries.supports(path,'network_metrics'):
        st.info('This dataset has no network-quality measurements. Select SolarWinds operations demo, or import an operational snapshot.')
        return
    site=site_selection(path,'quality_site')
    records=inventory(path)
    choices={r[0]:r[1] for r in records['rows'] if site is None or r[2]==site}
    if records['truncated']: st.warning('Device choices show the first 100 inventory devices. All devices includes every matching device.')
    if st.session_state.get('quality_device',0) not in [0,*choices]: st.session_state.quality_device=0
    device=st.selectbox('Device',[0,*choices],format_func=lambda v:choices[v] if v else 'All devices',key='quality_device') or None
    bounds=queries.quality_summary(path,site_id=site,device_id=device)
    if not bounds['records']:
        st.info('No network-quality records are available for this selection.')
        return
    first=datetime.strptime(bounds['first_record'],'%Y-%m-%d %H:%M:%S').date()
    last=datetime.strptime(bounds['last_record'],'%Y-%m-%d %H:%M:%S').date()
    dates=st.date_input('UTC date range (inclusive)',value=(first,last),key='quality_dates')
    if len(dates)!=2:
        st.info('Choose both dates.');return
    response=st.number_input('Slow response threshold (ms) — strictly above',min_value=0,max_value=100000,value=100,key='quality_response')
    loss=st.slider('Packet-loss threshold (%) — strictly above',0,100,5,key='quality_loss')
    try:
        options=dict(site_id=site,device_id=device,start=dates[0].strftime('%Y-%m-%d 00:00:00'),end=(dates[1]+timedelta(days=1)).strftime('%Y-%m-%d 00:00:00'))
        summary=queries.quality_summary(path,response_threshold=response,loss_threshold=loss,**options)
        result=queries.quality_history(path,**options)
    except (ValueError,OverflowError) as error:
        st.warning(str(error));return
    a,b=st.columns(2);c,d=st.columns(2)
    a.metric('Network records',summary['records'])
    b.metric('Mean recorded response',f"{summary['mean_response_ms']:.2f} ms" if summary['mean_response_ms'] is not None else '—')
    c.metric(f'Records above {response} ms',summary['slow_records'])
    d.metric(f'Records above {loss}% loss',summary['loss_records'])
    st.metric('p95 of recorded response averages',f"{summary['p95_response_ms']:.2f} ms" if summary['p95_response_ms'] is not None else '—')
    st.caption('p95 uses the nearest-rank method over known exported response averages, not individual packets or web requests.')
    unknown=summary['records']-summary['response_records']
    st.caption(f"{unknown} records have unknown response time; these are excluded from the response mean, not treated as zero. Means are unweighted across records.")
    st.info('Packet loss and sparse polls do not define exact downtime, SLA availability, or application response time. Recorded response times are monitoring measurements, not web-request latency.')
    if not result['rows']:
        st.info('No measurements match these dates.');return
    if result['truncated']: st.warning('The chart and table show the latest 100 records. Summary metrics cover all matching records.')
    data=frame(result)
    data['collected_at']=pd.to_datetime(data['collected_at'],utc=True)
    data=data.sort_values(['collected_at','hostname'])
    metric=st.radio('Measurement',['Response time','Packet loss'],horizontal=True,key='quality_metric')
    column,unit=('response_ms','ms') if metric=='Response time' else ('packet_loss_pct','%')
    connect=st.checkbox('Connect recorded points',value=False,key='quality_connect',help='Connecting lines are visual guides only; missing intervals remain unknown.')
    st.altair_chart(history_chart(data,column,metric,unit=unit,connect=connect),width='stretch')
    st.caption('UTC timestamps. Null response times remain missing values; lines are not evidence about unobserved intervals.')
    labels={'collected_at':'Recorded (UTC)','hostname':'Device','response_ms':'Response (ms)','packet_loss_pct':'Loss (%)'}
    st.dataframe(data.rename(columns=labels),hide_index=True)
    export=data.copy();export['collected_at']=export['collected_at'].dt.strftime('%Y-%m-%d %H:%M:%S');export=export.rename(columns=labels)
    st.download_button('Download displayed network records',csv_text({'columns':list(export.columns),'rows':export.values.tolist()}),'network-quality-utc.csv','text/csv')


def trigger_chart(data):
    import altair as alt
    data=data.copy()
    data['day']=pd.to_datetime(data['utc_date'],utc=True)
    return alt.Chart(data).mark_bar().encode(
        x=alt.X('day:T',title='Trigger date (UTC)',scale=alt.Scale(type='utc'),axis=alt.Axis(format='%b %d')),
        y=alt.Y('triggers:Q',title='Recorded triggers',axis=alt.Axis(tickMinStep=1)),
        tooltip=[alt.Tooltip('utc_date:N',title='UTC date'),alt.Tooltip('triggers:Q',title='Recorded triggers')],
    ).properties(height=250)
