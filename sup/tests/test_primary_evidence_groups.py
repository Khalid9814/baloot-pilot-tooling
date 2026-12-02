"""Tests for PR-scoped indexed evidence group descriptions."""
import hashlib
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'sup'))
from primary_evidence_parts import evidence
import state_generation


HEAD = 'a' * 40


class PrimaryEvidenceGroupTests(unittest.TestCase):
    def setUp(self):
        self.rows = []
        self.artifacts = {}
        for pr, run in ((8, 'gate'), (8, 'review'), (9, 'gate')):
            transcript = ('transcript %s %s\n' % (pr, run)).encode()
            transcript_digest = hashlib.sha256(transcript).hexdigest()
            identity = {
                'version': 1,
                'pr': pr,
                'head': HEAD,
                'run': run,
                'transcript_sha256': transcript_digest,
            }
            identity_raw = (json.dumps(identity, sort_keys=True, separators=(',', ':')) + '\n').encode()
            row = {
                'pr': pr,
                'head': HEAD,
                'run': run,
                'transcript_sha256': transcript_digest,
                'identity_sha256': hashlib.sha256(identity_raw).hexdigest(),
            }
            base = 'evidence/%s/%s/%s/' % (pr, HEAD, run)
            self.rows.append(row)
            self.artifacts[base + 'transcript.md'] = transcript
            self.artifacts[base + 'identity.json'] = identity_raw

    def test_complete_group_describes_database_row_and_every_tuple_member(self):
        group = evidence.describe_index_group(self.rows, 8, self.artifacts_for(8))
        self.assertEqual(group['pr'], 8)
        self.assertEqual(len(group['rows']), 2)
        self.assertEqual(len(group['members']), 4)
        self.assertEqual(set(group['members']), set(self.artifacts_for(8)))
        self.assertEqual(group['database']['name'], 'evidence/index.sqlite3')
        self.assertEqual(
            group['database']['sha256'],
            evidence.canonical_index_digest(group['rows']),
        )

    def test_group_projects_rows_and_members_to_one_pr(self):
        group = evidence.describe_index_group(self.rows, 9, self.artifacts_for(9))
        self.assertEqual([row['pr'] for row in group['rows']], [9])
        self.assertEqual(set(group['members']), set(self.artifacts_for(9)))

    def test_group_refuses_missing_tuple_member_exactly(self):
        artifacts = self.artifacts_for(8)
        artifacts.pop(next(iter(artifacts)))
        with self.assertRaises(ValueError) as error:
            evidence.describe_index_group(self.rows, 8, artifacts)
        self.assertEqual(str(error.exception), 'indexed evidence tuple incomplete or stale')

    def test_member_validation_refuses_unreferenced_path_exactly(self):
        row = self.rows[0]
        with self.assertRaises(ValueError) as error:
            evidence.validate_tuple_member('evidence/unindexed.md', b'unindexed', row)
        self.assertEqual(str(error.exception), 'invalid evidence index row')

    def test_shared_group_digest_is_stable_across_row_order(self):
        first = evidence.describe_index_group(self.rows, 8, self.artifacts_for(8))
        second = evidence.describe_index_group(list(reversed(self.rows)), 8, self.artifacts_for(8))
        self.assertEqual(first['database'], second['database'])
        self.assertEqual(first['members'], second['members'])

    def test_database_member_digest_ignores_sqlite_row_insertion_order(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = self.database_bytes(root / 'first.sqlite3', self.rows)
            second = self.database_bytes(root / 'second.sqlite3', list(reversed(self.rows)))
            self.assertNotEqual(first, second)
            self.assertEqual(
                evidence.member_digest('evidence/index.sqlite3', first, root),
                evidence.member_digest('evidence/index.sqlite3', second, root),
            )

    def test_state_snapshot_preserves_raw_hash_and_selected_members(self):
        with tempfile.TemporaryDirectory() as temporary:
            state = Path(temporary)
            evidence.publish(state, 8, HEAD, 'gate', b'published transcript\n')
            orphan = state / 'evidence' / '8' / 'unindexed.txt'
            orphan.parent.mkdir(parents=True, exist_ok=True)
            orphan.write_text('orphan')
            record = state_generation.snapshot(state)
            database = state / 'evidence' / 'index.sqlite3'
            self.assertEqual(record['files']['evidence/index.sqlite3']['sha256'],
                             hashlib.sha256(database.read_bytes()).hexdigest())
            self.assertIn('evidence/8/%s/gate/transcript.md' % HEAD, record['files'])
            self.assertIn('evidence/8/unindexed.txt', record['files'])

    def test_state_snapshot_keeps_main_behavior_for_missing_group_member(self):
        with tempfile.TemporaryDirectory() as temporary:
            state = Path(temporary)
            evidence.publish(state, 8, HEAD, 'gate', b'published transcript\n')
            transcript = state / 'evidence' / '8' / HEAD / 'gate' / 'transcript.md'
            transcript.unlink()
            record = state_generation.snapshot(state)
            self.assertIn('evidence/index.sqlite3', record['files'])
            self.assertNotIn('evidence/8/%s/gate/transcript.md' % HEAD, record['files'])

    def test_snapshot_keeps_selected_sidecar_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            state = Path(temporary)
            evidence.publish(state, 8, HEAD, 'gate', b'published transcript\n')
            sidecar = state / 'evidence' / 'index.sqlite3-wal'
            sidecar.write_bytes(b'sidecar bytes')
            record = state_generation.snapshot(state)
            self.assertEqual(record['files']['evidence/index.sqlite3-wal']['sha256'],
                             hashlib.sha256(sidecar.read_bytes()).hexdigest())

    def test_snapshot_keeps_selected_filter_for_indexed_run_suffixes(self):
        for run in ('gate.log', 'gate.tmp', 'gate.lock', 'gate.mutex', 'wake-receipts'):
            with self.subTest(run=run), tempfile.TemporaryDirectory() as temporary:
                state = Path(temporary)
                evidence.publish(state, 8, HEAD, run, b'published transcript\n')
                record = state_generation.snapshot(state)
                self.assertIn('evidence/index.sqlite3', record['files'])
                self.assertNotIn('evidence/8/%s/%s/transcript.md' % (HEAD, run),
                                 record['files'])

    def test_snapshot_round_trip_installs_raw_index_hash_into_empty_and_populated_state(self):
        for populated in (False, True):
            with self.subTest(populated=populated), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                source = root / 'source'
                destination = root / 'destination'
                source.mkdir()
                destination.mkdir()
                evidence.publish(source, 8, HEAD, 'gate', b'published transcript\n')
                if populated:
                    (source / 'unrelated.txt').write_text('keep me')
                    (destination / 'unrelated.txt').write_text('keep me')
                baseline = state_generation.snapshot(destination)
                remote = state_generation.snapshot(source)
                incoming = state_generation.exchange(baseline, remote)['pull']
                state_generation.install(destination, incoming, baseline)
                installed = state_generation.snapshot(destination)
                self.assertEqual(installed['files']['evidence/index.sqlite3'],
                                 remote['files']['evidence/index.sqlite3'])
                self.assertEqual(installed['files']['evidence/8/%s/gate/transcript.md' % HEAD],
                                 remote['files']['evidence/8/%s/gate/transcript.md' % HEAD])
                if populated:
                    self.assertEqual((destination / 'unrelated.txt').read_text(), 'keep me')

    def artifacts_for(self, pr):
        prefix = 'evidence/%s/' % pr
        return {name: raw for name, raw in self.artifacts.items() if name.startswith(prefix)}

    def database_bytes(self, path, rows):
        with sqlite3.connect(path) as connection:
            connection.execute(
                'CREATE TABLE evidence (pr INTEGER NOT NULL, head TEXT NOT NULL, run TEXT NOT NULL, '
                'transcript_sha256 TEXT NOT NULL, identity_sha256 TEXT NOT NULL, UNIQUE(pr, head, run))'
            )
            connection.executemany(
                'INSERT INTO evidence VALUES (?, ?, ?, ?, ?)',
                [tuple(row[key] for key in (
                    'pr', 'head', 'run', 'transcript_sha256', 'identity_sha256'
                )) for row in rows],
            )
        return path.read_bytes()


if __name__ == '__main__':
    unittest.main()
