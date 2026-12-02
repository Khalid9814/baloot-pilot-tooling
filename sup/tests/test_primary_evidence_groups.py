"""Tests for PR-scoped indexed evidence group descriptions."""
import hashlib
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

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

    def test_group_refuses_unexpected_member_exactly(self):
        artifacts = self.artifacts_for(8)
        artifacts['evidence/8/unindexed.md'] = b'unindexed'
        with self.assertRaises(ValueError) as error:
            evidence.describe_index_group(self.rows, 8, artifacts)
        self.assertEqual(str(error.exception), 'invalid evidence index row')

    def test_group_refuses_member_digest_mismatch_exactly(self):
        artifacts = self.artifacts_for(8)
        name = next(iter(artifacts))
        artifacts[name] += b'changed'
        with self.assertRaises(ValueError) as error:
            evidence.describe_index_group(self.rows, 8, artifacts)
        self.assertEqual(str(error.exception), 'indexed evidence tuple incomplete or stale')

    def test_group_allows_digest_only_description(self):
        group = evidence.describe_index_group(self.rows, 8)
        self.assertEqual(set(group['members']), set(self.artifacts_for(8)))
        self.assertEqual(set(group['records']), set(group['members']))

    def test_group_allows_partial_artifacts_when_incomplete(self):
        artifacts = self.artifacts_for(8)
        name = next(iter(artifacts))
        group = evidence.describe_index_group(
            self.rows, 8, {name: artifacts[name]}, complete=False
        )
        self.assertEqual(set(group['members']), set(self.artifacts_for(8)))

    def test_member_validation_refuses_unreferenced_path_exactly(self):
        row = self.rows[0]
        with self.assertRaises(ValueError) as error:
            evidence.validate_tuple_member('evidence/unindexed.md', b'unindexed', row)
        self.assertEqual(str(error.exception), 'invalid evidence index row')

    def test_tuple_validation_refuses_empty_transcript_exactly(self):
        row = self.rows[0]
        name = next(name for name in self.artifacts if name.endswith('transcript.md'))
        with self.assertRaises(ValueError) as error:
            evidence.validate_tuple_member(name, b' \n', row)
        self.assertEqual(str(error.exception), 'invalid evidence index row')

    def test_tuple_validation_refuses_bad_member_path_exactly(self):
        row = self.rows[0]
        with self.assertRaises(ValueError) as error:
            evidence._validate_tuple_member('evidence/8/bad', b'raw', row)
        self.assertEqual(str(error.exception), 'invalid evidence index row')

    def test_tuple_validation_refuses_wrong_leaf_exactly(self):
        row = self.rows[0]
        name = 'evidence/8/%s/gate/other.txt' % HEAD
        identity = {
            'version': 1,
            'pr': row['pr'],
            'head': row['head'],
            'run': row['run'],
            'transcript_sha256': row['transcript_sha256'],
        }
        raw = (json.dumps(identity, sort_keys=True, separators=(',', ':')) + '\n').encode()
        with self.assertRaises(ValueError) as error:
            evidence._validate_tuple_member(name, raw, row)
        self.assertEqual(str(error.exception), 'invalid evidence index row')

    def test_tuple_validation_refuses_oversized_transcript_exactly(self):
        row = self.rows[0]
        name = next(name for name in self.artifacts if name.endswith('transcript.md'))
        raw = b'x' * (evidence.TRANSCRIPT_LIMIT + 1)
        with self.assertRaises(ValueError) as error:
            evidence.validate_tuple_member(name, raw, row)
        self.assertEqual(str(error.exception), 'invalid evidence index row')

    def test_tuple_validation_refuses_malformed_identity_json_exactly(self):
        row = self.rows[0]
        name = next(name for name in self.artifacts if name.endswith('identity.json'))
        with self.assertRaises(ValueError) as error:
            evidence.validate_tuple_member(name, b'{bad json', row)
        self.assertEqual(str(error.exception), 'invalid evidence index row')

    def test_tuple_validation_refuses_mismatched_identity_exactly(self):
        row = self.rows[0]
        name = next(name for name in self.artifacts if name.endswith('identity.json'))
        identity = json.loads(self.artifacts[name])
        identity['head'] = 'b' * 40
        raw = (json.dumps(identity, sort_keys=True, separators=(',', ':')) + '\n').encode()
        with self.assertRaises(ValueError) as error:
            evidence.validate_tuple_member(name, raw, row)
        self.assertEqual(str(error.exception), 'invalid evidence index row')

    def test_tuple_validation_refuses_non_canonical_identity_types_exactly(self):
        row = dict(self.rows[0])
        name = next(name for name in self.artifacts if name.endswith('identity.json'))
        base = json.loads(self.artifacts[name])
        for field, value in (('version', True), ('head', 'A' * 40), ('run', '')):
            with self.subTest(field=field):
                identity = dict(base)
                identity[field] = value
                raw = (json.dumps(identity, sort_keys=True, separators=(',', ':')) + '\n').encode()
                row['identity_sha256'] = hashlib.sha256(raw).hexdigest()
                with self.assertRaises(ValueError) as error:
                    evidence.validate_tuple_member(name, raw, row)
                self.assertEqual(str(error.exception), 'invalid evidence index row')

    def test_tuple_validation_refuses_duplicate_identity_keys_exactly(self):
        row = self.rows[0]
        name = next(name for name in self.artifacts if name.endswith('identity.json'))
        raw = self.artifacts[name].replace(b'"version":1', b'"version":1,"version":1')
        row = dict(row)
        row['identity_sha256'] = hashlib.sha256(raw).hexdigest()
        with self.assertRaises(ValueError) as error:
            evidence.validate_tuple_member(name, raw, row)
        self.assertEqual(str(error.exception), 'invalid evidence index row')

    def test_tuple_validation_refuses_non_finite_identity_numbers_exactly(self):
        row = self.rows[0]
        name = next(name for name in self.artifacts if name.endswith('identity.json'))
        raw = self.artifacts[name].replace(b'"pr":8', b'"pr":NaN')
        row = dict(row)
        row['identity_sha256'] = hashlib.sha256(raw).hexdigest()
        with self.assertRaises(ValueError) as error:
            evidence.validate_tuple_member(name, raw, row)
        self.assertEqual(str(error.exception), 'invalid evidence index row')

    def test_tuple_validation_refuses_mismatched_identity_run_exactly(self):
        self.assert_identity_field_refused('run', 'review')

    def test_tuple_validation_refuses_mismatched_identity_pr_exactly(self):
        self.assert_identity_field_refused('pr', 9)

    def test_tuple_validation_refuses_mismatched_identity_transcript_digest_exactly(self):
        self.assert_identity_field_refused('transcript_sha256', 'b' * 64)

    def test_tuple_validation_accepts_valid_transcript_and_identity(self):
        row = self.rows[0]
        names = [name for name in self.artifacts if name.startswith('evidence/8/')]
        for name in names[:2]:
            with self.subTest(name=name):
                self.assertIsNone(
                    evidence.validate_tuple_member(name, self.artifacts[name], row)
                )

    def test_tuple_validation_accepts_transcript_at_exact_limit(self):
        row = self.rows[0]
        name = next(name for name in self.artifacts if name.endswith('transcript.md'))
        with patch.object(evidence, 'TRANSCRIPT_LIMIT', 4):
            self.assertIsNone(evidence._validate_tuple_member(name, b'abcd', row))

    def test_database_member_digest_refuses_nullable_pr_exactly(self):
        self.assert_schema_refused(
            'CREATE TABLE evidence (pr INTEGER, head TEXT NOT NULL, run TEXT NOT NULL, '
            'transcript_sha256 TEXT NOT NULL, identity_sha256 TEXT NOT NULL, UNIQUE(pr, head, run))'
        )

    def test_database_member_digest_refuses_wrong_primary_key_exactly(self):
        self.assert_schema_refused(
            'CREATE TABLE evidence (pr INTEGER NOT NULL, head TEXT NOT NULL, run TEXT NOT NULL, '
            'transcript_sha256 TEXT NOT NULL, identity_sha256 TEXT NOT NULL, '
            'PRIMARY KEY(pr, head, run))'
        )

    def test_database_member_digest_refuses_extra_unique_key_column_exactly(self):
        self.assert_schema_refused(
            'CREATE TABLE evidence (pr INTEGER NOT NULL, head TEXT NOT NULL, run TEXT NOT NULL, '
            'transcript_sha256 TEXT NOT NULL, identity_sha256 TEXT NOT NULL, '
            'UNIQUE(pr, head, run, identity_sha256))'
        )

    def test_database_member_digest_refuses_extra_column_exactly(self):
        self.assert_schema_refused(
            'CREATE TABLE evidence (pr INTEGER NOT NULL, head TEXT NOT NULL, run TEXT NOT NULL, '
            'transcript_sha256 TEXT NOT NULL, identity_sha256 TEXT NOT NULL, extra TEXT, '
            'UNIQUE(pr, head, run))'
        )

    def test_database_member_digest_refuses_partial_unique_index_exactly(self):
        self.assert_schema_refused(
            'CREATE TABLE evidence (pr INTEGER NOT NULL, head TEXT NOT NULL, run TEXT NOT NULL, '
            'transcript_sha256 TEXT NOT NULL, identity_sha256 TEXT NOT NULL); '
            'CREATE UNIQUE INDEX evidence_key ON evidence(pr, head, run) WHERE pr > 1000'
        )

    def test_database_member_digest_refuses_wrong_column_order_exactly(self):
        self.assert_schema_refused(
            'CREATE TABLE evidence (pr INTEGER NOT NULL, head TEXT NOT NULL, run TEXT NOT NULL, '
            'transcript_sha256 TEXT NOT NULL, identity_sha256 TEXT NOT NULL); '
            'CREATE UNIQUE INDEX evidence_key ON evidence(pr, run, head)'
        )

    def test_database_member_digest_refuses_non_unique_index_with_duplicate_keys_exactly(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            database = root / 'non-unique-index.sqlite3'
            first = dict(self.rows[0])
            second = dict(first)
            second['transcript_sha256'] = 'b' * 64
            second['identity_sha256'] = 'c' * 64
            with sqlite3.connect(database) as connection:
                self.create_index_table(connection, unique=False)
                connection.execute('CREATE INDEX k ON evidence(pr, head, run)')
                connection.executemany(
                    'INSERT INTO evidence VALUES (?, ?, ?, ?, ?)',
                    [tuple(row[key] for key in (
                        'pr', 'head', 'run', 'transcript_sha256', 'identity_sha256'
                    )) for row in (first, second)],
                )
            with self.assertRaises(ValueError) as error:
                evidence.member_digest(
                    'evidence/index.sqlite3', database.read_bytes(), root
                )
            self.assertEqual(str(error.exception), 'invalid evidence index row')

    def test_database_member_digest_ignores_unique_index_on_another_table_exactly(self):
        self.assert_schema_refused(
            'CREATE TABLE evidence (pr INTEGER NOT NULL, head TEXT NOT NULL, run TEXT NOT NULL, '
            'transcript_sha256 TEXT NOT NULL, identity_sha256 TEXT NOT NULL); '
            'CREATE TABLE other (pr INTEGER, head TEXT, run TEXT); '
            'CREATE UNIQUE INDEX other_key ON other(pr, head, run)'
        )

    def test_database_member_digest_preserves_row_field_order(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            database = root / 'row.sqlite3'
            with sqlite3.connect(database) as connection:
                self.create_index_table(connection)
                connection.execute(
                    'INSERT INTO evidence VALUES (?, ?, ?, ?, ?)',
                    tuple(self.rows[0][key] for key in (
                        'pr', 'head', 'run', 'transcript_sha256', 'identity_sha256'
                    )),
                )
            self.assertEqual(
                evidence.member_digest('evidence/index.sqlite3', database.read_bytes(), root),
                evidence.canonical_index_digest([self.rows[0]]),
            )

    def test_database_member_digest_accepts_quoted_unique_index_name(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            database = root / 'quoted-index.sqlite3'
            with sqlite3.connect(database) as connection:
                connection.execute(
                    'CREATE TABLE evidence (pr INTEGER NOT NULL, head TEXT NOT NULL, '
                    'run TEXT NOT NULL, transcript_sha256 TEXT NOT NULL, '
                    'identity_sha256 TEXT NOT NULL)'
                )
                connection.execute('CREATE UNIQUE INDEX "a""b" ON evidence(pr, head, run)')
            raw = database.read_bytes()
            self.assertEqual(
                evidence.member_digest('evidence/index.sqlite3', raw, root),
                evidence.canonical_index_digest([]),
            )

    def test_validated_rows_wraps_database_errors_exactly(self):
        class BrokenConnection:
            def execute(self, _query):
                raise sqlite3.DatabaseError('query failed')

        with self.assertRaises(ValueError) as error:
            evidence._validated_rows(BrokenConnection())
        self.assertEqual(str(error.exception), 'invalid evidence index row')

    def test_group_digest_only_description_preserves_member_digests_and_records(self):
        group = evidence.describe_index_group(self.rows, 8)
        identity_name = next(name for name in group['members'] if name.endswith('identity.json'))
        transcript_name = next(name for name in group['records'] if name.endswith('transcript.md'))
        row = next(record for record in self.rows if record['run'] == 'gate')
        self.assertEqual(group['members'][identity_name], row['identity_sha256'])
        self.assertEqual(group['records'][transcript_name], row)

    def test_transferred_rows_refuses_missing_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            missing = Path(temporary) / 'missing'
            with self.assertRaises(FileNotFoundError):
                evidence.transferred_rows(b'x', missing)

    def test_tuple_validation_refuses_unrecognized_leaf_suffixes_exactly(self):
        row = self.rows[0]
        for name, raw in (
            ('evidence/8/%s/gate/other.md' % HEAD, b'transcript'),
            ('evidence/8/%s/gate/other.json' % HEAD, self.artifacts[
                next(path for path in self.artifacts if path.endswith('identity.json'))
            ]),
        ):
            with self.subTest(name=name), self.assertRaises(ValueError) as error:
                evidence._validate_tuple_member(name, raw, row)
            self.assertEqual(str(error.exception), 'invalid evidence index row')

    def test_shared_group_digest_is_stable_across_row_order(self):
        first = evidence.describe_index_group(self.rows, 8, self.artifacts_for(8))
        second = evidence.describe_index_group(list(reversed(self.rows)), 8, self.artifacts_for(8))
        self.assertEqual(first['database'], second['database'])
        self.assertEqual(first['members'], second['members'])

    def test_canonical_index_digest_refuses_invalid_row(self):
        row = dict(self.rows[0])
        row['identity_sha256'] = 'bad'
        with self.assertRaises(ValueError) as error:
            evidence.canonical_index_digest([row])
        self.assertEqual(str(error.exception), 'invalid row')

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

    def test_database_member_digest_refuses_nonzero_user_version_exactly(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            database = root / 'bad-version.sqlite3'
            with sqlite3.connect(database) as connection:
                self.create_index_table(connection)
                connection.execute('PRAGMA user_version=1')
            with self.assertRaises(ValueError) as error:
                evidence.member_digest('evidence/index.sqlite3', database.read_bytes(), root)
            self.assertEqual(str(error.exception), 'invalid evidence index row')

    def test_database_member_digest_refuses_missing_unique_key_exactly(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            database = root / 'bad-key.sqlite3'
            with sqlite3.connect(database) as connection:
                self.create_index_table(connection, unique=False)
            with self.assertRaises(ValueError) as error:
                evidence.member_digest('evidence/index.sqlite3', database.read_bytes(), root)
            self.assertEqual(str(error.exception), 'invalid evidence index row')

    def test_database_member_digest_refuses_invalid_schema_exactly(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            database = root / 'bad-schema.sqlite3'
            with sqlite3.connect(database) as connection:
                connection.execute(
                    'CREATE TABLE evidence (pr TEXT NOT NULL, head TEXT NOT NULL, run TEXT NOT NULL, '
                    'transcript_sha256 TEXT NOT NULL, identity_sha256 TEXT NOT NULL, UNIQUE(pr, head, run))'
                )
            with self.assertRaises(ValueError) as error:
                evidence.member_digest('evidence/index.sqlite3', database.read_bytes(), root)
            self.assertEqual(str(error.exception), 'invalid evidence index row')

    def test_database_member_digest_refuses_invalid_row_exactly(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            database = root / 'bad-row.sqlite3'
            with sqlite3.connect(database) as connection:
                self.create_index_table(connection)
                connection.execute(
                    'INSERT INTO evidence VALUES (?, ?, ?, ?, ?)',
                    (0, HEAD, 'gate', 'a' * 64, 'b' * 64),
                )
            with self.assertRaises(ValueError) as error:
                evidence.member_digest('evidence/index.sqlite3', database.read_bytes(), root)
            self.assertEqual(str(error.exception), 'invalid evidence index row')

    def test_transferred_rows_refuses_invalid_database_and_cleans_temporary_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with self.assertRaises(ValueError) as error:
                evidence.transferred_rows(b'not a SQLite database', root)
            self.assertEqual(str(error.exception), 'invalid evidence index snapshot')
            self.assertEqual(list(root.iterdir()), [])

    def test_transferred_rows_refuses_failed_integrity_check_and_closes(self):
        class BrokenConnection:
            closed = False

            def execute(self, _query):
                return self

            def fetchone(self):
                return ('corrupt',)

            def close(self):
                self.closed = True

        connection = BrokenConnection()
        with tempfile.TemporaryDirectory() as temporary:
            with patch('sqlite3.connect', return_value=connection), patch.object(
                evidence, '_validated_rows', return_value=[]
            ):
                with self.assertRaises(ValueError) as error:
                    evidence.transferred_rows(b'placeholder', Path(temporary))
            self.assertEqual(str(error.exception), 'invalid evidence index snapshot')
            self.assertTrue(connection.closed)

    def test_non_index_member_digest_hashes_transferred_bytes(self):
        raw = b'evidence transcript bytes'
        self.assertEqual(
            evidence.member_digest('evidence/run/transcript.md', raw, Path('.')),
            hashlib.sha256(raw).hexdigest(),
        )

    def test_main_parity_guard_snapshot_preserves_raw_hash_and_selected_members(self):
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

    def test_main_parity_guard_snapshot_keeps_missing_group_member_behavior(self):
        with tempfile.TemporaryDirectory() as temporary:
            state = Path(temporary)
            evidence.publish(state, 8, HEAD, 'gate', b'published transcript\n')
            transcript = state / 'evidence' / '8' / HEAD / 'gate' / 'transcript.md'
            transcript.unlink()
            record = state_generation.snapshot(state)
            self.assertIn('evidence/index.sqlite3', record['files'])
            self.assertNotIn('evidence/8/%s/gate/transcript.md' % HEAD, record['files'])

    def test_main_parity_guard_snapshot_keeps_selected_sidecar_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            state = Path(temporary)
            evidence.publish(state, 8, HEAD, 'gate', b'published transcript\n')
            sidecar = state / 'evidence' / 'index.sqlite3-wal'
            sidecar.write_bytes(b'sidecar bytes')
            record = state_generation.snapshot(state)
            self.assertEqual(record['files']['evidence/index.sqlite3-wal']['sha256'],
                             hashlib.sha256(sidecar.read_bytes()).hexdigest())

    def test_main_parity_guard_snapshot_keeps_selected_filter_for_indexed_run_suffixes(self):
        for run in ('gate.log', 'gate.tmp', 'gate.lock', 'gate.mutex', 'wake-receipts'):
            with self.subTest(run=run), tempfile.TemporaryDirectory() as temporary:
                state = Path(temporary)
                evidence.publish(state, 8, HEAD, run, b'published transcript\n')
                record = state_generation.snapshot(state)
                self.assertIn('evidence/index.sqlite3', record['files'])
                self.assertNotIn('evidence/8/%s/%s/transcript.md' % (HEAD, run),
                                 record['files'])

    def test_main_parity_guard_snapshot_round_trip_installs_raw_index_hash(self):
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

    def assert_identity_field_refused(self, field, value):
        row = self.rows[0]
        name = next(name for name in self.artifacts if name.endswith('identity.json'))
        identity = json.loads(self.artifacts[name])
        identity[field] = value
        raw = (json.dumps(identity, sort_keys=True, separators=(',', ':')) + '\n').encode()
        with self.assertRaises(ValueError) as error:
            evidence.validate_tuple_member(name, raw, row)
        self.assertEqual(str(error.exception), 'invalid evidence index row')

    def assert_schema_refused(self, schema_sql):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            database = root / 'bad-schema.sqlite3'
            with sqlite3.connect(database) as connection:
                connection.executescript(schema_sql)
            with self.assertRaises(ValueError) as error:
                evidence.member_digest('evidence/index.sqlite3', database.read_bytes(), root)
            self.assertEqual(str(error.exception), 'invalid evidence index row')

    def database_bytes(self, path, rows):
        with sqlite3.connect(path) as connection:
            self.create_index_table(connection)
            connection.executemany(
                'INSERT INTO evidence VALUES (?, ?, ?, ?, ?)',
                [tuple(row[key] for key in (
                    'pr', 'head', 'run', 'transcript_sha256', 'identity_sha256'
                )) for row in rows],
            )
        return path.read_bytes()

    def create_index_table(self, connection, unique=True):
        constraint = ', UNIQUE(pr, head, run)' if unique else ''
        connection.execute(
            'CREATE TABLE evidence (pr INTEGER NOT NULL, head TEXT NOT NULL, run TEXT NOT NULL, '
            'transcript_sha256 TEXT NOT NULL, identity_sha256 TEXT NOT NULL%s)' % constraint
        )


if __name__ == '__main__':
    unittest.main()
