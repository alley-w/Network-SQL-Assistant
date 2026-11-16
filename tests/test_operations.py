import json
import tempfile
import unittest
from pathlib import Path
from contextlib import closing
from network_sql.operations_demo import payload,create_snapshot
from network_sql.import_snapshot import import_snapshot
from network_sql.source import read_only_connection,application_schema,validate_schema
from network_sql.executor import execute_query


class OperationalContractTests(unittest.TestCase):
    def test_complete_operational_snapshot_and_read_permissions(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'operations.db'
            counts=create_snapshot(path)
            self.assertEqual(counts['alert_occurrences'],12)
            self.assertEqual(counts['network_metrics'],1171)
            validate_schema(path)
            with closing(read_only_connection(path)) as db:
                self.assertIn('CREATE TABLE alert_occurrences',application_schema(db))
            self.assertEqual(execute_query(path,'SELECT COUNT(*) FROM alert_occurrences WHERE cleared_at IS NULL')['rows'],[[3]])
            with self.assertRaises(ValueError):
                execute_query(path,'DELETE FROM alert_occurrences')

    def test_bad_lifecycle_future_dates_references_and_measurements_do_not_publish(self):
        for mutation in ['future','ack_before_trigger','unknown_device','loss','zero_latency','missing_context']:
            data=payload()
            if mutation=='future': data['alert_occurrences'][0]['triggered_at']='2027-01-01 00:00:00'
            if mutation=='ack_before_trigger': data['alert_occurrences'][0]['acknowledged_at']='2026-01-01 00:00:00'
            if mutation=='unknown_device': data['alert_occurrences'][0]['device_id']=999
            if mutation=='loss': data['network_metrics'][0]['packet_loss_pct']=101
            if mutation=='zero_latency': data['network_metrics'][0].update(packet_loss_pct=100,response_ms=0)
            if mutation=='missing_context': del data['snapshot_context']
            with tempfile.TemporaryDirectory() as directory:
                source,target=Path(directory)/'export.json',Path(directory)/'snapshot.db'
                source.write_text(json.dumps(data))
                with self.subTest(mutation=mutation),self.assertRaises(ValueError):
                    import_snapshot(source,target)
                self.assertFalse(target.exists())
