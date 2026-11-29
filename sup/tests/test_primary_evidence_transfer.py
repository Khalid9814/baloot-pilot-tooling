import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SUP = ROOT / 'sup'
if str(SUP) not in sys.path:
    sys.path.insert(0, str(SUP))

import state_generation as sg
from primary_evidence_parts import evidence


class PrimaryEvidenceTransfer(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / 'evidence').mkdir()
        self.db = self.root / 'evidence' / 'index.sqlite3'
        with sqlite3.connect(self.db) as connection:
            connection.execute('CREATE TABLE evidence (pr INTEGER NOT NULL, head TEXT NOT NULL, run TEXT NOT NULL, transcript_sha256 TEXT NOT NULL, identity_sha256 TEXT NOT NULL, UNIQUE(pr, head, run))')

    def tearDown(self):
        self.temp.cleanup()

    def row(self, pr=8, run='run-a', transcript='a'):
        return (pr, 'a' * 40, run, hashlib.sha256(transcript.encode()).hexdigest(), 'b' * 64)

    def make_db(self, path, rows):
        with sqlite3.connect(path) as connection:
            connection.execute('CREATE TABLE evidence (pr INTEGER NOT NULL, head TEXT NOT NULL, run TEXT NOT NULL, transcript_sha256 TEXT NOT NULL, identity_sha256 TEXT NOT NULL, UNIQUE(pr, head, run))')
            connection.executemany('INSERT INTO evidence VALUES (?, ?, ?, ?, ?)', rows)

    def backup(self, claim_locked=False):
        destination = self.root / 'snapshot.sqlite3'
        return evidence.snapshot_index(self.root, destination, claim_locked=claim_locked)

    def test_snapshot_rejects_malformed_index_database(self):
        self.db.write_bytes(b'not sqlite')
        with self.assertRaises(ValueError) as error:
            self.backup()
        self.assertEqual(str(error.exception), 'invalid evidence index snapshot')

    def test_snapshot_rejects_invalid_index_row(self):
        with sqlite3.connect(self.db) as connection:
            connection.execute("INSERT INTO evidence VALUES (0, 'bad', 'x', 'bad', 'bad')")
        with self.assertRaises(ValueError) as error:
            self.backup()
        self.assertEqual(str(error.exception), 'invalid evidence index row')

    def test_snapshot_refuses_hot_journal_file(self):
        (self.root / 'evidence' / 'index.sqlite3-journal').touch()
        with self.assertRaises(ValueError) as error:
            self.backup(claim_locked=True)
        self.assertEqual(str(error.exception), 'immutable primary evidence snapshot has hot journal')

    def test_snapshot_refuses_hot_journal_symlink(self):
        target = self.root / 'target'
        target.touch()
        (self.root / 'evidence' / 'index.sqlite3-journal').symlink_to(target)
        with self.assertRaises(ValueError) as error:
            self.backup(claim_locked=True)
        self.assertEqual(str(error.exception), 'immutable primary evidence snapshot has hot journal')

    def test_merge_scoped_rows_conflict_leaves_database_unchanged(self):
        row = self.row()
        with sqlite3.connect(self.db) as connection:
            connection.execute('INSERT INTO evidence VALUES (?, ?, ?, ?, ?)', row)
        incoming = self.root / 'incoming.sqlite3'
        changed = (*row[:3], 'c' * 64, row[4])
        self.make_db(incoming, [changed])
        with self.assertRaises(ValueError) as error:
            evidence.merge_scoped_rows(self.db, incoming)
        self.assertEqual(str(error.exception), 'conflicting indexed evidence identity')
        with sqlite3.connect(self.db) as connection:
            self.assertEqual(connection.execute('SELECT * FROM evidence').fetchall(), [row])

    def test_state_generation_selects_indexed_evidence(self):
        self.assertTrue(sg.selected('evidence/index.sqlite3'))
        self.assertFalse(sg.selected('evidence/index.sqlite3-journal'))
        self.assertFalse(sg.selected('evidence/index.sqlite3-wal'))

    def test_authoritative_evidence_is_pr_scoped(self):
        self.assertTrue(sg.authoritative('evidence/index.sqlite3', 9))
        self.assertTrue(sg.authoritative('evidence/9/' + 'a' * 40 + '/run-a/transcript.md', 9))
        self.assertFalse(sg.authoritative('evidence/8/' + 'a' * 40 + '/run-a/transcript.md', 9))

    def test_snapshot_install_snapshot_revision_is_stable(self):
        with sqlite3.connect(self.db) as connection:
            connection.execute('INSERT INTO evidence VALUES (?, ?, ?, ?, ?)', self.row())
        first = sg.snapshot(self.root)
        self.assertIn('evidence/index.sqlite3', first['files'])
        self.assertEqual(first['files']['evidence/index.sqlite3']['sha256'],
                         evidence.canonical_index_digest([dict(zip(('pr', 'head', 'run', 'transcript_sha256', 'identity_sha256'), self.row()))]))
        second = sg.snapshot(self.root)
        self.assertEqual(first['revision'], second['revision'])


if __name__ == '__main__':
    unittest.main()
