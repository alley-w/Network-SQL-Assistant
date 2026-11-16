import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from network_sql.database import seed
from network_sql.source import read_only_connection, application_schema, validate_schema


class SourceTests(unittest.TestCase):
    def test_queryable_schema_excludes_internal_and_unrelated_tables(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'snapshot.db'
            seed(path)
            with closing(sqlite3.connect(path)) as db, db:
                db.execute('CREATE TABLE snapshot_metadata (source TEXT)')
                db.execute('CREATE TABLE unrelated_data (private_field TEXT)')
            with closing(read_only_connection(path)) as db:
                schema=application_schema(db)
            self.assertIn('CREATE TABLE devices',schema)
            self.assertNotIn('snapshot_metadata',schema)
            self.assertNotIn('unrelated_data',schema)
            self.assertNotIn('private_field',schema)

    def test_special_filename_is_opened_read_only_without_creating_other_files(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'snapshot # 1?.db'
            seed(path)
            validate_schema(path)
            with closing(read_only_connection(path)) as db:
                self.assertEqual(db.execute('SELECT COUNT(*) FROM devices').fetchone()[0],6)
                with self.assertRaises(sqlite3.OperationalError):
                    db.execute('DELETE FROM devices')
            self.assertEqual(len(list(Path(directory).iterdir())),1)
