import tempfile
import unittest
from pathlib import Path

from network_sql.adapters.solarwinds import import_orion
from network_sql import monitoring
from network_sql.executor import execute_query

FIXTURES = Path(__file__).resolve().parents[1] / 'network_sql' / 'fixtures'


class ReportingTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / 'demo.db'
        import_orion(FIXTURES / 'orion_nodes_simulated.json', FIXTURES / 'orion_history_simulated.json', self.path, simulated=True)

    def test_summary_and_half_open_range(self):
        all_rows = monitoring.summary(self.path)
        self.assertEqual((all_rows['records'], all_rows['devices'], all_rows['high_cpu_records']), (6, 3, 3))
        west = monitoring.summary(self.path, site_id=1)
        self.assertEqual((west['records'], west['devices']), (4, 2))
        hour = monitoring.summary(self.path, start='2026-11-01 12:00:00', end='2026-11-01 13:00:00')
        self.assertEqual((hour['records'], hour['high_cpu_records']), (3, 1))
        exact = monitoring.summary(self.path, device_id=201, threshold=83)
        self.assertEqual(exact['high_cpu_records'], 0)
        self.assertEqual(exact['mean_cpu'], 67.5)

    def test_empty_results_and_conflicting_filters(self):
        values = monitoring.summary(self.path, site_id=2, device_id=101)
        self.assertEqual(values['records'], 0)
        self.assertIsNone(values['mean_cpu'])
        self.assertEqual(values['high_cpu_records'], 0)
        self.assertEqual(monitoring.history(self.path, device_id=999)['rows'], [])

    def test_boundaries_ids_and_thresholds_reject_invalid_input(self):
        for values in [dict(site_id='1 OR 1=1'), dict(device_id=True), dict(site_id=0), dict(start='yesterday'), dict(start='2026-11-02 00:00:00', end='2026-11-01 00:00:00'), dict(threshold=101), dict(threshold=float('nan'))]:
            with self.subTest(values=values), self.assertRaises(ValueError):
                monitoring.summary(self.path, **values)

    def test_parameters_are_values_not_sql_and_restrictions_remain(self):
        result = execute_query(self.path, 'SELECT hostname FROM devices WHERE hostname=?', parameters=["' OR 1=1 --"])
        self.assertEqual(result['rows'], [])
        with self.assertRaises(ValueError):
            execute_query(self.path, 'DELETE FROM devices WHERE id=?', parameters=[101])

    def test_history_order_is_deterministic(self):
        rows = monitoring.history(self.path)['rows']
        self.assertEqual(rows[0][:2], ['2026-11-01 13:00:00', 'demo-east-router'])
        self.assertEqual(len(rows), 6)


class ChartTimezoneTests(unittest.TestCase):
    def test_chart_uses_utc_scale_and_explicit_utc_tooltips(self):
        import pandas as pd
        from network_sql.dashboard import history_chart
        data = pd.DataFrame({'collected_at':pd.to_datetime(['2026-11-01T12:00:00Z'],utc=True), 'hostname':['demo'], 'cpu_pct':[91]})
        chart = history_chart(data, 'cpu_pct', 'CPU').to_dict()
        self.assertEqual(chart['encoding']['x']['scale']['type'], 'utc')
        self.assertEqual(chart['encoding']['x']['title'], 'Recorded at (UTC)')
        rows = next(iter(chart['datasets'].values()))
        self.assertEqual(rows[0]['recorded_utc'],'2026-11-01 12:00:00 UTC')
