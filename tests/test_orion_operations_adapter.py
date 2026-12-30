import copy
import json
import tempfile
import unittest
from pathlib import Path
from network_sql.operations_demo import payload
from network_sql.adapters.orion_operations import normalize_bundle,import_bundle
from network_sql.executor import execute_query


from network_sql.operations_demo import export_bundle as bundle


class OrionOperationalAdapterTests(unittest.TestCase):
    def test_history_round_trip_counts_triggers_not_actions_and_handles_unsorted_rows(self):
        raw=bundle()
        self.assertEqual(len(raw['alert_objects']['results']),5)
        self.assertEqual(len({r['AlertObjectID'] for r in raw['alert_history']['results'] if r['AlertActiveID'] in {1,2,3}}),1)
        raw['alert_history']['results'].append({'AlertHistoryID':9999,'AlertActiveID':1,'AlertObjectID':1001,'EventType':6,'TimeStamp':'2026-11-04T12:01:00Z'})
        raw['alert_history']['results'].reverse()
        normalized=normalize_bundle(raw)
        self.assertEqual(normalized['alert_occurrences'],payload()['alert_occurrences'])
        with tempfile.TemporaryDirectory() as directory:
            source,target=Path(directory)/'bundle.json',Path(directory)/'snapshot.db'
            source.write_text(json.dumps(raw));import_bundle(source,target,simulated=True)
            self.assertEqual(execute_query(target,'SELECT COUNT(*) FROM alert_occurrences')['rows'],[[12]])

    def test_refuses_incomplete_unacknowledge_and_unknown_entity_lifecycles(self):
        for mode in ['missing_trigger','unacknowledge','unknown_entity','duplicate_event','unknown_severity']:
            raw=bundle()
            if mode=='missing_trigger': raw['alert_history']['results']=[r for r in raw['alert_history']['results'] if not(r['AlertActiveID']==1 and r['EventType']==0)]
            if mode=='unacknowledge': raw['alert_history']['results'][1]['EventType']=7
            if mode=='unknown_entity': raw['alert_objects']['results'][0]['EntityType']='Orion.NPM.Interfaces'
            if mode=='duplicate_event': raw['alert_history']['results'].append(copy.deepcopy(raw['alert_history']['results'][0]))
            if mode=='unknown_severity': raw['alert_configurations']['results'][0]['Severity']=99
            with self.subTest(mode=mode),self.assertRaises(ValueError): normalize_bundle(raw)

    def test_all_documented_severities_and_network_only_snapshot(self):
        raw=bundle();raw['cpu_history']['results']=[]
        raw['alert_configurations']['results']=[{'AlertID':i+1,'Name':str(i),'Severity':i} for i in range(5)]
        normalized=normalize_bundle(raw)
        self.assertEqual([r['severity'] for r in normalized['alert_definitions']],['info','warning','critical','serious','notice'])
        self.assertEqual(normalized['device_metrics'],[])
        with tempfile.TemporaryDirectory() as directory:
            source,target=Path(directory)/'bundle.json',Path(directory)/'snapshot.db';source.write_text(json.dumps(raw))
            import_bundle(source,target)
            self.assertEqual(execute_query(target,'SELECT COUNT(*) FROM device_metrics')['rows'],[[0]])
            self.assertEqual(execute_query(target,'SELECT COUNT(*) FROM network_metrics')['rows'],[[1171]])

    def test_bundled_simulation_provenance_cannot_be_accidentally_downgraded(self):
        from contextlib import closing
        from network_sql.source import read_only_connection
        from network_sql.metadata import read_metadata
        raw=bundle()
        with tempfile.TemporaryDirectory() as directory:
            source,target=Path(directory)/'bundle.json',Path(directory)/'snapshot.db'
            source.write_text(json.dumps(raw));import_bundle(source,target,simulated=False)
            with closing(read_only_connection(target)) as db:
                self.assertTrue(read_metadata(db)['simulated'])
        raw['simulated']='yes'
        with self.assertRaises(ValueError): normalize_bundle(raw)
