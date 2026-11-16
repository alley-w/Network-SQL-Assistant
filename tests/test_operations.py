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
        for mutation in ['future','ack_before_trigger','unknown_device','loss','zero_latency','missing_context','future_cpu']:
            data=payload()
            if mutation=='future': data['alert_occurrences'][0]['triggered_at']='2027-01-01 00:00:00'
            if mutation=='ack_before_trigger': data['alert_occurrences'][0]['acknowledged_at']='2026-01-01 00:00:00'
            if mutation=='unknown_device': data['alert_occurrences'][0]['device_id']=999
            if mutation=='loss': data['network_metrics'][0]['packet_loss_pct']=101
            if mutation=='zero_latency': data['network_metrics'][0].update(packet_loss_pct=100,response_ms=0)
            if mutation=='future_cpu': data['device_metrics'][0]['collected_at']='2027-01-01 00:00:00'
            if mutation=='missing_context': del data['snapshot_context']
            with tempfile.TemporaryDirectory() as directory:
                source,target=Path(directory)/'export.json',Path(directory)/'snapshot.db'
                source.write_text(json.dumps(data))
                with self.subTest(mutation=mutation),self.assertRaises(ValueError):
                    import_snapshot(source,target)
                self.assertFalse(target.exists())


class OperationalQueryTests(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory();self.addCleanup(self.directory.cleanup)
        self.path=Path(self.directory.name)/'operations.db';create_snapshot(self.path)

    def test_alert_state_and_denominators(self):
        from network_sql.operations_reporting import alert_summary,alerts,alert_window
        values=alert_summary(self.path)
        self.assertEqual((values['triggers'],values['open_alerts'],values['unacknowledged']),(12,3,2))
        self.assertEqual(values['acknowledged_count'],6)
        self.assertEqual(values['mean_ack_minutes'],7.83)
        self.assertEqual(alert_summary(self.path,state='acknowledged_open')['triggers'],1)
        self.assertEqual(alert_summary(self.path,severity='critical',state='open')['triggers'],3)
        self.assertEqual(alert_summary(self.path,severity='info')['triggers'],0)
        rows=alerts(self.path,state='open')['rows']
        self.assertEqual({row[0]:row[-1] for row in rows},{11:30,10:3710,3:4920})
        window=alert_window(self.path,3)
        self.assertEqual(len(window['rows']),4)
        self.assertEqual(window['rows'][0][:3],['2026-11-04 12:00:00',250,20])

    def test_null_response_is_not_zero_and_filter_bounds(self):
        from network_sql.operations_reporting import quality_summary,quality_history
        values=quality_summary(self.path)
        self.assertEqual(values['records'],1171)
        self.assertEqual(values['p95_response_ms'],24)
        self.assertEqual(values['response_records'],1169)
        self.assertEqual((values['slow_records'],values['loss_records']),(3,4))
        values=quality_summary(self.path,device_id=202,start='2026-11-03 22:00:00',end='2026-11-03 23:00:00')
        self.assertEqual(values['records'],1)
        self.assertIsNone(values['mean_response_ms'])
        self.assertIsNone(values['p95_response_ms'])
        self.assertEqual(values['mean_loss_pct'],100)
        self.assertTrue(quality_history(self.path)['truncated'])

    def test_reference_questions_are_independently_verified(self):
        from tools.verify_operations import verify
        report=verify(Path(self.directory.name)/'report.json')
        self.assertEqual((report['passed'],report['total']),(21,21))
        self.assertEqual(report['unsupported_cases_not_tested'],4)


    def test_noise_rankings_and_short_clearances_have_explicit_meaning(self):
        from network_sql.operations_reporting import alert_rankings
        rules=alert_rankings(self.path)
        rows={row[1]:row for row in rules['rows']}
        self.assertEqual(rows['Packet loss'][2:], [4,1,1,2])
        devices=alert_rankings(self.path,'device')
        self.assertEqual(devices['rows'][0][1:3],['demo-central-switch',4])
        filtered=alert_rankings(self.path,'rule',state='unacknowledged')
        self.assertEqual(sum(row[2] for row in filtered['rows']),2)

    def test_percentile_matches_independent_nearest_rank_oracle(self):
        import math,random,sqlite3
        from datetime import datetime,timedelta
        from network_sql.operations_reporting import quality_summary
        rng=random.Random(19)
        for size in [0,1,2,19,20,21,100,501]:
            values=[rng.randrange(0,300) if i%7 else None for i in range(size)]
            with closing(sqlite3.connect(self.path)) as db,db:
                db.execute('DELETE FROM network_metrics')
                db.executemany('INSERT INTO network_metrics VALUES (?,?,?,?)',[(101,(datetime(2026,11,1)+timedelta(seconds=i)).strftime('%Y-%m-%d %H:%M:%S'),value,0) for i,value in enumerate(values)])
            known=sorted(value for value in values if value is not None)
            expected=known[math.ceil(0.95*len(known))-1] if known else None
            with self.subTest(size=size):
                self.assertEqual(quality_summary(self.path)['p95_response_ms'],expected)

    def test_correlation_reference_uses_semantic_filters_not_fixture_occurrence_id(self):
        import sqlite3
        cases=json.loads((Path(__file__).resolve().parents[1]/'network_sql'/'fixtures'/'operations_cases.json').read_text())
        case=next(c for c in cases if c['id']=='correlation_window')
        with closing(sqlite3.connect(self.path)) as db,db:
            db.execute('UPDATE alert_occurrences SET id=id+10000')
        self.assertEqual(execute_query(self.path,case['sql'])['rows'],case['expected_rows'])

    def test_trigger_date_range_applies_to_all_alert_views_and_keeps_snapshot_state(self):
        from network_sql.operations_reporting import alert_summary,alerts,alert_trends,alert_rankings
        options=dict(start='2026-11-04 00:00:00',end='2026-11-05 00:00:00')
        summary=alert_summary(self.path,**options)
        self.assertEqual(summary['triggers'],3)
        self.assertEqual(summary['open_alerts'],1)
        self.assertEqual(len(alerts(self.path,**options)['rows']),3)
        self.assertEqual(alert_trends(self.path,**options)['rows'],[['2026-11-04',3]])
        self.assertEqual(sum(row[2] for row in alert_rankings(self.path,**options)['rows']),3)
        self.assertEqual(alert_summary(self.path,start='2026-11-06 00:00:00',end='2026-11-07 00:00:00')['triggers'],0)
        for start,end in [('bad','2026-11-05 00:00:00'),('2026-11-05 00:00:00','2026-11-04 00:00:00')]:
            with self.assertRaises(ValueError): alert_summary(self.path,start=start,end=end)

    def test_alert_display_cap_preserves_full_counts_and_deterministic_latest_order(self):
        import sqlite3
        from network_sql.operations_reporting import alerts,alert_summary,alert_rankings
        with closing(sqlite3.connect(self.path)) as db,db:
            db.execute('DELETE FROM alert_occurrences')
            db.executemany('INSERT INTO alert_occurrences VALUES (?,?,?,?,?,?)',[
                (identity,1,101,'2026-11-07 23:00:00',None,None) for identity in range(1,151)])
        history=alerts(self.path)
        self.assertTrue(history['truncated'])
        self.assertEqual(len(history['rows']),100)
        self.assertEqual([row[0] for row in history['rows']],list(range(150,50,-1)))
        summary=alert_summary(self.path)
        self.assertEqual((summary['triggers'],summary['open_alerts'],summary['unacknowledged']),(150,150,150))
        self.assertEqual(summary['acknowledged_count'],0)
        self.assertIsNone(summary['mean_ack_minutes'])
        self.assertEqual(alert_rankings(self.path)['rows'][0][2],150)
