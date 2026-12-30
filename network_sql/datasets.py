"""Session-local dataset selection for Streamlit; never changes process configuration."""
import os
from pathlib import Path

import streamlit as st

from network_sql.adapters.solarwinds import import_orion
from network_sql.source import database_path, describe_dataset, validate_schema

SYNTHETIC = 'Synthetic SQL lab'
ORION = 'SolarWinds Orion demo'
ORION_WEEK = 'SolarWinds Orion week demo'
OPERATIONS = 'SolarWinds operations demo'
CONFIGURED = 'Configured snapshot'
UPLOADED = 'Imported this session'
ORION_PATH = Path('data/orion-guided-demo-v1.db')
FIXTURES = Path(__file__).resolve().parent / 'fixtures'


def dataset_options():
    return [SYNTHETIC, ORION, ORION_WEEK, OPERATIONS] + ([CONFIGURED] if os.environ.get('NETWORK_DB_PATH', '').strip() else []) + ([UPLOADED] if st.session_state.get('uploaded_snapshot') else [])


def selected_dataset():
    return st.session_state.get('dataset', CONFIGURED if os.environ.get('NETWORK_DB_PATH', '').strip() else SYNTHETIC)


def current_database():
    selected = selected_dataset()
    if selected == OPERATIONS:
        from network_sql.operations_demo import create_snapshot
        path=Path('data/orion-operations-demo-v1.db')
        if not path.exists():
            try:
                create_snapshot(path)
            except FileExistsError:
                pass
        validate_schema(path)
        return path
    if selected == ORION_WEEK:
        from network_sql.week_demo import create_snapshot
        path = Path('data/orion-week-demo-v1.db')
        if not path.exists():
            try:
                create_snapshot(path)
            except FileExistsError:
                pass
        validate_schema(path)
        return path
    if selected == ORION:
        if not ORION_PATH.exists():
            try:
                import_orion(FIXTURES / 'orion_nodes_simulated.json', FIXTURES / 'orion_history_simulated.json', ORION_PATH, simulated=True)
            except FileExistsError:
                # Another browser session may have published the same demo first.
                pass
        validate_schema(ORION_PATH)
        return ORION_PATH
    if selected == SYNTHETIC:
        from network_sql.database import seed
        path = Path('data/network.db')
        seed(path)
        return path
    if selected == UPLOADED:
        path = Path(st.session_state['uploaded_snapshot'])
        validate_schema(path)
        return path
    if selected == CONFIGURED:
        return database_path()
    raise ValueError('Choose an available dataset in the sidebar.')


def current_caption(path=None):
    if selected_dataset() == SYNTHETIC:
        return 'Synthetic dataset · November 1–7, 2026 · All timestamps are UTC'
    return describe_dataset(path or current_database())
