import tempfile
import unittest
from pathlib import Path

from network_sql.week_demo import responses, create_snapshot
from network_sql.executor import execute_query
from network_sql import monitoring


class WeekDemoTests(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path=Path(self.directory.name)/'week.db'
        self.counts=create_snapshot(self.path)

    def test_reproducible_inventory_patterns_and_deliberate_gaps(self):
        self.assertEqual(responses(),responses())
        self.assertEqual(self.counts,{'sites':3,'devices':8,'device_metrics':1171})
        values=monitoring.summary(self.path)
        self.assertEqual((values['records'],values['devices'],values['high_cpu_records']),(1171,7,59))
        self.assertEqual(monitoring.summary(self.path,device_id=303)['records'],0)
        self.assertEqual(monitoring.summary(self.path,device_id=202)['records'],163)
        self.assertEqual(values['first_record'],'2026-11-01 00:00:00')
        self.assertEqual(values['last_record'],'2026-11-07 23:00:00')

    def test_latest_history_cap_does_not_change_full_summary(self):
        history=monitoring.history(self.path)
        self.assertEqual(len(history['rows']),100)
        self.assertTrue(history['truncated'])
        self.assertEqual(monitoring.summary(self.path)['records'],1171)
        self.assertEqual(monitoring.summary(self.path,device_id=101)['high_cpu_records'],56)

    def test_no_demo_overwrite(self):
        original=self.path.read_bytes()
        with self.assertRaises(ValueError):
            create_snapshot(self.path)
        self.assertEqual(self.path.read_bytes(),original)
