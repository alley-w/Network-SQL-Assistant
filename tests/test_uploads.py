import json
import tempfile
import unittest
from pathlib import Path

from network_sql.uploads import import_uploads
from network_sql.executor import execute_query

FIXTURES = Path(__file__).resolve().parents[1] / 'network_sql' / 'fixtures'


class UploadTests(unittest.TestCase):
    def test_orion_bytes_publish_unique_snapshots_without_work_files(self):
        files = [(FIXTURES / name).read_bytes() for name in ['orion_nodes_simulated.json','orion_history_simulated.json']]
        with tempfile.TemporaryDirectory() as directory:
            first, counts = import_uploads('orion', files, directory=directory, simulated=True)
            second, _ = import_uploads('orion', files, directory=directory, simulated=True)
            self.assertNotEqual(first, second)
            self.assertEqual(counts['devices'], 3)
            self.assertEqual(execute_query(first,'SELECT COUNT(*) FROM devices')['rows'],[[3]])
            self.assertEqual(len(list(Path(directory).iterdir())),2)

    def test_bad_files_never_publish_a_database(self):
        with tempfile.TemporaryDirectory() as directory:
            for kind,files in [('unknown',[b'{}']),('normalized',[]),('orion',[b'{}']),('normalized',[b'not JSON']),('normalized',[b'{}']),('normalized',[b'x'*20_000_001])]:
                with self.subTest(kind=kind,size=sum(len(f) for f in files)), self.assertRaises(ValueError):
                    import_uploads(kind,files,directory=directory)
                self.assertEqual(list(Path(directory).iterdir()),[])


    def test_operational_bundle_import_runs_adapter_and_preserves_alerts(self):
        from network_sql.operations_demo import export_bundle
        with tempfile.TemporaryDirectory() as directory:
            path,counts=import_uploads('orion_operations',[json.dumps(export_bundle()).encode()],directory=directory,simulated=True)
            self.assertEqual(counts['alert_occurrences'],12)
            self.assertEqual(execute_query(path,'SELECT COUNT(*) FROM alert_occurrences WHERE cleared_at IS NULL')['rows'],[[3]])
