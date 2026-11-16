"""Local snapshot upload workflow; exported content is never sent to a model."""
import streamlit as st

from network_sql.uploads import import_uploads
from network_sql.workspace import UPLOADED


def import_files(kind, uploads, simulated):
    try:
        contents = [upload.getvalue() for upload in uploads if upload is not None]
        path, counts = import_uploads(kind, contents, simulated=simulated)
    except (OSError, ValueError) as error:
        st.session_state.import_error = str(error)
        st.session_state.pop('import_success', None)
        return
    st.session_state.uploaded_snapshot = str(path)
    st.session_state.dataset = UPLOADED
    st.session_state.import_success = counts
    st.session_state.pop('import_error', None)
    from network_sql.ui import change_dataset
    change_dataset()


def import_data():
    st.title('Import monitoring data')
    st.write('Create a local snapshot from JSON exports, then explore it using the same read-only query controls.')
    st.caption('Importing makes no model requests. Files are processed by the local app and saved in its Docker data volume.')
    kind = st.radio('Export format', ['Normalized snapshot', 'SolarWinds Orion responses', 'SolarWinds operational bundle'], key='upload_kind')
    uploads = []
    simulated = False
    if kind == 'Normalized snapshot':
        uploads.append(st.file_uploader('Normalized JSON export', type=['json'], key='upload_normalized'))
        with st.expander('Required normalized format'):
            st.json({'sites':[{'id':1,'name':'Example site'}],
                     'devices':[{'id':1,'hostname':'router-01','site_id':1,'device_type':'router'}],
                     'device_metrics':[{'device_id':1,'collected_at':'2026-11-01 12:00:00','cpu_pct':92,'memory_pct':43}]})
    elif kind == 'SolarWinds Orion responses':
        uploads.append(st.file_uploader('Orion nodes response JSON', type=['json'], key='upload_nodes'))
        uploads.append(st.file_uploader('Orion CPU/memory history response JSON', type=['json'], key='upload_history'))
        simulated = st.checkbox('These are simulated records', key='upload_simulated')
        st.info('Export Site and DeviceType as explicit inventory aliases. History needs NodeID, DateTime, AvgLoad, and AvgPercentMemoryUsed. DateTime requires an explicit timezone.')
    else:
        uploads.append(st.file_uploader('Operational Orion bundle JSON',type=['json'],key='upload_operations'))
        simulated=st.checkbox('These are simulated records',key='upload_operations_simulated')
        st.info('The bundle includes inventory, CPU/network history, alert definitions, node-scoped alert objects, lifecycle history, and an explicit snapshot timestamp. Only complete simple lifecycles are supported.')
        st.caption('The authored sample includes a simulation flag that is preserved even if the checkbox is left clear.')
        with st.expander('Download an authored sample bundle'):
            import json
            from network_sql.operations_demo import export_bundle
            st.download_button('Download simulated operational bundle',json.dumps(export_bundle(),indent=2),'orion-operations-simulated.json','application/json')
    st.caption('Each file: at most 20 MB. A new snapshot is created; existing files are never overwritten. Importing does not anonymize your data.')
    st.button('Import snapshot', type='primary', disabled=any(upload is None for upload in uploads),
              on_click=import_files, args=({'Normalized snapshot':'normalized','SolarWinds Orion responses':'orion','SolarWinds operational bundle':'orion_operations'}[kind], uploads, simulated))
    if 'import_error' in st.session_state:
        st.error(st.session_state.import_error)
    if 'import_success' in st.session_state:
        counts = st.session_state.import_success
        st.success(f"Snapshot selected: {counts['sites']} sites · {counts['devices']} devices · {counts['device_metrics']} CPU/memory records.")
        if 'network_metrics' in counts:
            st.caption(f"Network-quality records: {counts['network_metrics']}")
        if 'alert_occurrences' in counts:
            st.caption(f"Alert definitions: {counts['alert_definitions']} · Alert occurrences: {counts['alert_occurrences']}")
        st.write('Open an investigation page or Explore data to inspect it. Ask a question uses this snapshot; model generation remains an explicit action.')
