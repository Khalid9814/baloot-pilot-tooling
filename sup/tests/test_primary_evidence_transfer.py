import base64
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
SUP = ROOT / 'sup'
if str(SUP) not in sys.path:
    sys.path.insert(0, str(SUP))

import state_generation as sg
import sync_result
from primary_evidence_parts import evidence


class PrimaryEvidenceTransfer(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / 'evidence').mkdir()
        self.db = self.root / 'evidence' / 'index.sqlite3'
        with sqlite3.connect(self.db) as connection:
            connection.execute(
                'CREATE TABLE evidence (pr INTEGER NOT NULL, head TEXT NOT NULL, run TEXT NOT NULL, '
                'transcript_sha256 TEXT NOT NULL, identity_sha256 TEXT NOT NULL, UNIQUE(pr, head, run))'
            )

    def tearDown(self):
        self.temp.cleanup()

    def row(self, pr=8, run='run-a', transcript='a'):
        return (pr, 'a' * 40, run, hashlib.sha256(transcript.encode()).hexdigest(), 'b' * 64)

    def make_db(self, path, rows):
        with sqlite3.connect(path) as connection:
            connection.execute(
                'CREATE TABLE evidence (pr INTEGER NOT NULL, head TEXT NOT NULL, run TEXT NOT NULL, '
                'transcript_sha256 TEXT NOT NULL, identity_sha256 TEXT NOT NULL, UNIQUE(pr, head, run))'
            )
            connection.executemany('INSERT INTO evidence VALUES (?, ?, ?, ?, ?)', rows)

    def backup(self, claim_locked=False):
        destination = self.root / 'snapshot.sqlite3'
        return evidence.snapshot_index(self.root, destination, claim_locked=claim_locked)

    def test_snapshot_rejects_malformed_index_database(self):
        self.db.write_bytes(b'not sqlite')
        with self.assertRaises(ValueError) as error:
            self.backup()
        self.assertEqual(str(error.exception), 'invalid evidence index snapshot')
        with self.subTest(case='integrity check failure after backup'):
            class Cursor:
                def fetchone(self):
                    return ('corrupt',)

            class Source:
                def backup(self, target):
                    return None

                def close(self):
                    return None

            class Target:
                def execute(self, statement):
                    return Cursor()

                def close(self):
                    return None

            with patch('sqlite3.connect', side_effect=[Source(), Target()]):
                with self.assertRaises(ValueError) as error:
                    self.backup()
            self.assertEqual(str(error.exception), 'invalid evidence index snapshot')

    def test_snapshot_rejects_invalid_index_row(self):
        with sqlite3.connect(self.db) as connection:
            connection.execute("INSERT INTO evidence VALUES (0, 'bad', 'x', 'bad', 'bad')")
        with self.assertRaises(ValueError) as error:
            self.backup()
        self.assertEqual(str(error.exception), 'invalid evidence index row')

    def test_snapshot_rejects_invalid_index_schema(self):
        with sqlite3.connect(self.db) as connection:
            connection.execute('DROP TABLE evidence')
            connection.execute(
                'CREATE TABLE evidence (pr INTEGER, head TEXT, run TEXT, '
                'transcript_sha256 TEXT, identity_sha256 TEXT, UNIQUE(pr, head, run))'
            )
            connection.execute('INSERT INTO evidence VALUES (?, ?, ?, ?, ?)', self.row())
        with self.assertRaises(ValueError) as error:
            self.backup()
        self.assertEqual(str(error.exception), 'invalid evidence index row')

    def test_snapshot_rejects_unknown_index_schema_version(self):
        with sqlite3.connect(self.db) as connection:
            connection.execute('PRAGMA user_version = 1')
        with self.assertRaises(ValueError) as error:
            self.backup()
        self.assertEqual(str(error.exception), 'invalid evidence index row')

    def test_snapshot_rejects_index_missing_unique_identity(self):
        with sqlite3.connect(self.db) as connection:
            connection.execute('DROP TABLE evidence')
            connection.execute(
                'CREATE TABLE evidence (pr INTEGER NOT NULL, head TEXT NOT NULL, run TEXT NOT NULL, '
                'transcript_sha256 TEXT NOT NULL, identity_sha256 TEXT NOT NULL)'
            )
        with self.assertRaises(ValueError) as error:
            self.backup()
        self.assertEqual(str(error.exception), 'invalid evidence index row')

    def test_snapshot_refuses_hot_journal_file(self):
        (self.root / 'evidence' / 'index.sqlite3-journal').touch()
        with self.assertRaises(ValueError) as error:
            self.backup(claim_locked=True)
        self.assertEqual(str(error.exception), 'immutable primary evidence snapshot has hot journal')

    def test_snapshot_refuses_hot_journal_symlink(self):
        target = self.root / 'missing-target'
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
        inserted = (row[0], row[1], 'run-0', 'd' * 64, 'e' * 64)
        self.make_db(incoming, [inserted, changed])
        staged = self.root / 'staged.sqlite3'
        with self.assertRaises(ValueError) as error:
            evidence.merge_scoped_rows(self.db, incoming, staged)
        self.assertEqual(str(error.exception), 'conflicting indexed evidence identity')
        for path in (self.db, staged):
            with sqlite3.connect(path) as connection:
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
        remote = self.root / 'remote'
        incoming = self._published_state(remote, 'run-a', b'a')
        local = self.root / 'local'
        local.mkdir()
        baseline = sg.snapshot(local)
        installed = sg.install(local, incoming, baseline)
        first = sg.snapshot(local)
        self.assertIn('evidence/index.sqlite3', first['files'])
        self.assertEqual(installed['revision'], incoming['revision'])
        self.assertEqual(first['revision'], incoming['revision'])
        with sqlite3.connect(local / 'evidence' / 'index.sqlite3') as connection:
            rows = evidence._validated_rows(connection)
        self.assertEqual(
            first['files']['evidence/index.sqlite3']['sha256'],
            evidence.canonical_index_digest(rows),
        )
        second = sg.snapshot(local)
        self.assertEqual(first['revision'], second['revision'])

    def test_transfer_receipt_database_member_uses_row_digest(self):
        evidence.publish(self.root, 8, 'a' * 40, 'run-a', b'a')
        local = sg.snapshot(self.root)
        remote = sg.snapshot(self.root)
        remote['files']['evidence/index.sqlite3']['data'] = base64.b64encode(b'other-bytes').decode()
        local_row = local['files']['evidence/index.sqlite3']
        remote_row = remote['files']['evidence/index.sqlite3']
        self.assertEqual(local_row['sha256'], remote_row['sha256'])
        self.assertNotEqual(local_row['data'], remote_row['data'])
        exchanged = sg.exchange(local, remote)
        self.assertEqual(
            exchanged['pull']['equal_hashes']['evidence/index.sqlite3'],
            local_row['sha256'],
        )
        receipt_state = self.root / 'receipt-state'
        receipt_state.mkdir()
        receipt_source = self.root / 'receipt-source'
        receipt_incoming = self._published_state(receipt_source, 'run-a', b'a')
        baseline = sg.snapshot(receipt_state)
        sg.install(receipt_state, receipt_incoming, baseline)
        self.assertEqual(
            sg.transfer_receipt(receipt_state)['expected_hashes']['evidence/index.sqlite3'],
            local_row['sha256'],
        )

    def test_exchange_installs_worker_only_indexed_evidence_with_artifacts(self):
        self.assertTrue(sg.two_way('evidence/index.sqlite3'))
        self.assertTrue(
            sg.two_way('evidence/9/' + 'b' * 40 + '/worker-run/transcript.md')
        )
        local = self.root / 'worker'
        remote = self.root / 'central'
        local.mkdir()
        remote.mkdir()
        (local / 'evidence').mkdir()
        (remote / 'evidence').mkdir()
        evidence.publish(remote, 8, 'a' * 40, 'central-run', b'central')
        evidence.publish(local, 9, 'b' * 40, 'worker-run', b'worker')
        local_snapshot = sg.snapshot(local)
        remote_snapshot = sg.snapshot(remote)

        exchange = sg.exchange(local_snapshot, remote_snapshot)
        tuple_name = 'evidence/9/' + 'b' * 40 + '/worker-run/transcript.md'
        self.assertNotIn(tuple_name, exchange['pull']['deleted'])
        self.assertIn(tuple_name, exchange['push']['files'])
        self.assertIn('evidence/index.sqlite3', exchange['pull']['files'])
        self.assertIn('evidence/index.sqlite3', exchange['push']['files'])
        installed = sg.install(local, exchange['pull'], local_snapshot)

        self.assertIn(tuple_name, installed['files'])
        with sqlite3.connect(local / 'evidence' / 'index.sqlite3') as connection:
            self.assertEqual(
                connection.execute('SELECT pr FROM evidence ORDER BY pr').fetchall(),
                [(8,), (9,)],
            )

    def test_exact_export_projects_index_to_requested_pr(self):
        state = self.root / 'central'
        state.mkdir()
        (state / 'evidence').mkdir()
        evidence.publish(state, 8, 'a' * 40, 'run-eight', b'eight')
        evidence.publish(state, 9, 'b' * 40, 'run-nine', b'nine')
        record = sg.snapshot(state)
        requested = sg.pr_revision(record, 8)
        with patch('code_generation.source_generation', return_value={'generation': 'g'}):
            with patch.object(sync_result, 'authority_code', return_value='code'):
                exported = sync_result.export_exact(state, 8, requested, 'g')

        raw = base64.b64decode(
            exported['files']['evidence/index.sqlite3']['data'],
            validate=True,
        )
        rows = evidence.transferred_rows(raw, state)
        self.assertEqual([row['pr'] for row in rows], [8])
        self.assertTrue(all(
            name == 'evidence/index.sqlite3' or name.startswith('evidence/8/')
            for name in exported['files']
        ))
        local = self.root / 'worker'
        local.mkdir()
        with patch.object(sync_result, 'check_exact_code'):
            installed = sync_result.install_exact(local, exported, 8, requested, 'g')
        self.assertIn('evidence/index.sqlite3', installed['files'])
        self.assertEqual(
            [row['pr'] for row in evidence.transferred_rows(
                base64.b64decode(
                    installed['files']['evidence/index.sqlite3']['data'],
                    validate=True,
                ),
                local,
            )],
            [8],
        )

    def test_install_refuses_incomplete_index_before_commit(self):
        remote = self.root / 'remote'
        incoming = self._published_state(remote, 'run-a', b'remote')
        for name in list(incoming['files']):
            if name.startswith('evidence/8/'):
                del incoming['files'][name]
        local = self.root / 'local'
        local.mkdir()
        baseline = sg.snapshot(local)

        with self.assertRaises(ValueError) as error:
            sg.install(local, incoming, baseline)

        self.assertEqual(
            str(error.exception),
            'indexed evidence tuple incomplete or stale',
        )
        self.assertFalse((local / 'evidence' / 'index.sqlite3').exists())

    def test_snapshot_uses_sqlite_backup_during_writer(self):
        writer = sqlite3.connect(self.db)
        writer.execute('BEGIN IMMEDIATE')
        writer.execute('INSERT INTO evidence VALUES (?, ?, ?, ?, ?)', self.row())
        record = sg.snapshot(self.root)
        raw = base64.b64decode(record['files']['evidence/index.sqlite3']['data'], validate=True)
        rows = evidence.transferred_rows(raw, self.root)
        writer.rollback()
        writer.close()
        self.assertEqual(rows, [])
        self.assertTrue(raw.startswith(b'SQLite format 3'))
    def test_snapshot_lock_free_sqlite_failure_maps_exactly(self):
        with self.subTest(case='unrollable hot journal'):
            journal = self.db.with_name(self.db.name + '-journal')
            journal.mkdir()
            with self.assertRaises(ValueError) as error:
                self.backup()
            self.assertEqual(str(error.exception), 'invalid evidence index snapshot')

    def test_snapshot_index_held_claim_mutex_does_not_reacquire(self):
        with evidence.claim_mutex(self.root):
            with patch.object(evidence, 'claim_mutex', side_effect=AssertionError('relocked')):
                _, rows = self.backup(claim_locked=True)
        self.assertEqual(rows, [])

    def test_snapshot_lock_free_does_not_wait_for_claim_mutex(self):
        completed = threading.Event()
        failures = []

        def take_snapshot():
            try:
                sg.snapshot(self.root)
            except Exception as error:
                failures.append(error)
            finally:
                completed.set()

        with evidence.claim_mutex(self.root):
            worker = threading.Thread(target=take_snapshot)
            worker.start()
            self.assertTrue(completed.wait(1))
        worker.join(2)
        self.assertEqual(failures, [])

    def test_snapshot_includes_only_referenced_tuple_artifacts(self):
        evidence.publish(self.root, 8, 'a' * 40, 'run-a', b'a')
        orphan = self.root / 'evidence' / '8' / ('c' * 40) / 'orphan'
        orphan.mkdir(parents=True)
        (orphan / 'transcript.md').write_bytes(b'orphan')
        result = sg.snapshot(self.root)
        self.assertIn('evidence/8/' + 'a' * 40 + '/run-a/transcript.md', result['files'])
        self.assertNotIn('evidence/8/' + 'c' * 40 + '/orphan/transcript.md', result['files'])

    def test_snapshot_refuses_missing_indexed_tuple_artifact(self):
        evidence.publish(self.root, 8, 'a' * 40, 'run-a', b'a')
        (self.root / 'evidence' / '8' / ('a' * 40) / 'run-a' / 'transcript.md').unlink()
        with self.assertRaises(ValueError) as error:
            sg.snapshot(self.root)
        self.assertEqual(str(error.exception), 'indexed evidence tuple incomplete or stale')

    def test_snapshot_refuses_changed_indexed_tuple_artifact(self):
        evidence.publish(self.root, 8, 'a' * 40, 'run-a', b'a')
        transcript = self.root / 'evidence' / '8' / ('a' * 40) / 'run-a' / 'transcript.md'
        transcript.write_bytes(b'changed')
        with self.assertRaises(ValueError) as error:
            sg.snapshot(self.root)
        self.assertEqual(str(error.exception), 'indexed evidence tuple incomplete or stale')

    def test_snapshot_refuses_identity_artifact_not_matching_index_row(self):
        evidence.publish(self.root, 8, 'a' * 40, 'run-a', b'a')
        identity_path = self.root / 'evidence' / '8' / ('a' * 40) / 'run-a' / 'identity.json'
        identity = {
            'version': 1,
            'pr': 9,
            'head': 'a' * 40,
            'run': 'run-a',
            'transcript_sha256': hashlib.sha256(b'a').hexdigest(),
        }
        raw = (json.dumps(identity, sort_keys=True, separators=(',', ':')) + '\n').encode()
        identity_path.write_bytes(raw)
        with sqlite3.connect(self.db) as connection:
            connection.execute(
                'UPDATE evidence SET identity_sha256=?',
                (hashlib.sha256(raw).hexdigest(),),
            )
        with self.assertRaises(ValueError) as error:
            sg.snapshot(self.root)
        self.assertEqual(str(error.exception), 'invalid evidence index row')

    def _published_state(self, path, run, transcript):
        path.mkdir(exist_ok=True)
        (path / 'evidence').mkdir(exist_ok=True)
        evidence.publish(path, 8, 'a' * 40, run, transcript)
        record = sg.snapshot(path)
        record.pop('counter_receipts', None)
        return record

    def test_state_generation_install_preserves_local_only_rows(self):
        local = self.root / 'local'
        local.mkdir()
        self._published_state(local, 'local-run', b'local')
        remote = self.root / 'remote'
        incoming = self._published_state(remote, 'remote-run', b'remote')
        baseline = sg.snapshot(local)
        sg.install(local, incoming, baseline)
        with sqlite3.connect(local / 'evidence' / 'index.sqlite3') as connection:
            rows = connection.execute('SELECT run FROM evidence ORDER BY run').fetchall()
        self.assertEqual(rows, [('local-run',), ('remote-run',)])

    def test_state_generation_install_rejects_conflicting_identity(self):
        local = self.root / 'local'
        local.mkdir()
        self._published_state(local, 'same-run', b'local')
        remote = self.root / 'remote'
        incoming = self._published_state(remote, 'same-run', b'remote')
        baseline = sg.snapshot(local)
        with self.assertRaises(ValueError) as error:
            sg.install(local, incoming, baseline)
        self.assertEqual(str(error.exception), 'conflicting indexed evidence identity')

    def test_state_generation_install_accepts_only_indexed_evidence(self):
        remote = self.root / 'remote'
        incoming = self._published_state(remote, 'run-a', b'remote')
        incoming['files']['evidence/8/' + 'a' * 40 + '/other/transcript.md'] = {
            'data': 'eA==',
            'sha256': hashlib.sha256(b'x').hexdigest(),
        }
        local = self.root / 'local'
        local.mkdir()
        baseline = sg.snapshot(local)
        with self.assertRaises(ValueError) as error:
            sg.install(local, incoming, baseline)
        self.assertEqual(
            str(error.exception),
            'unsafe state member: evidence/8/' + 'a' * 40 + '/other/transcript.md',
        )

    def test_state_generation_install_refuses_evidence_symlink(self):
        remote = self.root / 'remote'
        incoming = self._published_state(remote, 'run-a', b'remote')
        local = self.root / 'local'
        local.mkdir()
        baseline = sg.snapshot(local)
        tuple_path = local / 'evidence' / '8' / ('a' * 40) / 'run-a'
        tuple_path.mkdir(parents=True)
        (tuple_path / 'transcript.md').symlink_to(self.root / 'target')
        with self.assertRaises(ValueError) as error:
            sg.install(local, incoming, baseline)
        self.assertEqual(
            str(error.exception),
            'symlink state destination: evidence/8/' + 'a' * 40 + '/run-a/transcript.md',
        )

    def test_state_generation_install_rejects_changed_indexed_tuple(self):
        remote = self.root / 'remote'
        incoming = self._published_state(remote, 'run-a', b'remote')
        name = 'evidence/8/' + 'a' * 40 + '/run-a/transcript.md'
        raw = b'changed'
        incoming['files'][name]['data'] = base64.b64encode(raw).decode()
        incoming['files'][name]['sha256'] = hashlib.sha256(raw).hexdigest()
        local = self.root / 'local'
        local.mkdir()
        baseline = sg.snapshot(local)
        with self.assertRaises(ValueError) as error:
            sg.install(local, incoming, baseline)
        self.assertEqual(str(error.exception), 'state content hash differs: ' + name)

    def test_state_generation_database_member_install_and_revision(self):
        remote = self.root / 'remote'
        incoming = self._published_state(remote, 'run-a', b'remote')
        row = incoming['files']['evidence/index.sqlite3']
        raw = base64.b64decode(row['data'], validate=True)
        self.assertNotEqual(row['sha256'], hashlib.sha256(raw).hexdigest())
        local = self.root / 'local'
        local.mkdir()
        baseline = sg.snapshot(local)
        installed = sg.install(local, incoming, baseline)
        self.assertEqual(installed['revision'], incoming['revision'])
        self.assertEqual(
            installed['reconciliation']['installed_hashes']['evidence/index.sqlite3'],
            row['sha256'],
        )
        self.assertEqual(
            sg.transfer_receipt(local)['expected_hashes']['evidence/index.sqlite3'],
            row['sha256'],
        )

    def test_state_generation_database_member_rejects_changed_rows(self):
        remote = self.root / 'remote'
        incoming = self._published_state(remote, 'run-a', b'remote')
        incoming['files']['evidence/index.sqlite3']['sha256'] = 'f' * 64
        local = self.root / 'local'
        local.mkdir()
        baseline = sg.snapshot(local)
        with self.assertRaises(ValueError) as error:
            sg.install(local, incoming, baseline)
        self.assertEqual(str(error.exception), 'state content hash differs: evidence/index.sqlite3')

    def test_state_generation_database_member_rejects_invalid_bytes(self):
        remote = self.root / 'remote'
        incoming = self._published_state(remote, 'run-a', b'remote')
        incoming['files']['evidence/index.sqlite3']['data'] = 'bm90LXNxbGl0ZQ=='
        local = self.root / 'local'
        local.mkdir()
        baseline = sg.snapshot(local)
        with self.assertRaises(ValueError) as error:
            sg.install(local, incoming, baseline)
        self.assertEqual(str(error.exception), 'invalid evidence index snapshot')

    def test_database_member_conflict_backup_packed_and_unpacked(self):
        evidence.publish(self.root, 8, 'a' * 40, 'run-a', b'remote')
        record = sg.snapshot(self.root)
        database = record['files']['evidence/index.sqlite3']
        allowed = ('evidence/index.sqlite3',)
        for packed in (False, True):
            folder = 'database-packed' if packed else 'database-unpacked'
            sg.preserve_versions(
                self.root,
                folder,
                {'local': {'evidence/index.sqlite3': database}, 'remote': {}},
                allowed,
                packed=packed,
            )
        bad = dict(database, sha256=hashlib.sha256(
            base64.b64decode(database['data'], validate=True),
        ).hexdigest())
        self.assertNotEqual(bad['sha256'], database['sha256'])
        with self.assertRaises(ValueError) as error:
            sg.preserve_versions(
                self.root,
                'database-bad',
                {'local': {'evidence/index.sqlite3': bad}, 'remote': {}},
                allowed,
                packed=True,
            )
        self.assertEqual(
            str(error.exception),
            'conflict backup hash differs: evidence/index.sqlite3',
        )

    def test_sync_result_database_member_receipt_and_content_validation(self):
        state = self.root / 'central'
        state.mkdir()
        (state / 'evidence').mkdir()
        evidence.publish(state, 8, 'a' * 40, 'run-a', b'remote')
        record = sg.snapshot(state)
        requested = sg.pr_revision(record, 8)
        database = record['files']['evidence/index.sqlite3']
        raw = base64.b64decode(database['data'], validate=True)
        self.assertNotEqual(database['sha256'], hashlib.sha256(raw).hexdigest())
        only_database = {'evidence/index.sqlite3': {'sha256': database['sha256']}}
        with patch('code_generation.source_generation', return_value={'generation': 'g'}):
            with patch.object(sync_result, 'authority_code', return_value='code'):
                with patch.object(sync_result, 'authority_files', return_value=only_database):
                    exported = sync_result.export_exact(state, 8, requested, 'g')
        self.assertEqual(exported['files']['evidence/index.sqlite3']['sha256'], database['sha256'])
        exported_raw = base64.b64decode(
            exported['files']['evidence/index.sqlite3']['data'],
            validate=True,
        )
        self.assertEqual(
            evidence.member_digest('evidence/index.sqlite3', exported_raw, state),
            database['sha256'],
        )
        invalid = {'evidence/index.sqlite3': {'sha256': 'f' * 64}}
        with patch('code_generation.source_generation', return_value={'generation': 'g'}):
            with patch.object(sync_result, 'authority_code', return_value='code'):
                with patch.object(sync_result, 'authority_files', return_value=invalid):
                    with self.assertRaises(ValueError) as error:
                        sync_result.export_exact(state, 8, requested, 'g')
        self.assertEqual(
            str(error.exception),
            'central authority changed: evidence/index.sqlite3',
        )

if __name__ == '__main__':
    unittest.main()
