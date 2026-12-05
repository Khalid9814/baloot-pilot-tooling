"""Snapshot and transfer contract tests for indexed primary evidence."""
import base64
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'sup'))
from primary_evidence_parts import evidence
import state_generation

HEAD = 'a' * 40


class PrimaryEvidenceSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.state = Path(self.temp.name) / 'state'
        self.state.mkdir()
        self.reference = evidence.publish(self.state, 7, HEAD, 'gate', b'transcript\n')

    def tearDown(self):
        self.temp.cleanup()

    def error(self, function, message):
        with self.assertRaises(ValueError) as caught:
            function()
        self.assertEqual(str(caught.exception), message)

    def test_read_exact_cap_is_accepted(self):
        path = self.state / 'leaf'
        path.write_bytes(b'a' * 4096)
        self.assertEqual(len(evidence._read(path, 4096)), 4096)

    def test_read_cap_plus_one_refuses(self):
        path = self.state / 'leaf'
        path.write_bytes(b'a' * 4097)
        self.error(lambda: evidence._read(path, 4096), 'evidence leaf oversized')

    def test_read_refuses_directory(self):
        self.error(lambda: evidence._read(self.state, 10), 'evidence leaf is not regular')

    def test_read_refuses_fifo_without_hanging(self):
        path = self.state / 'fifo'
        os.mkfifo(path)
        result = []
        worker = threading.Thread(target=lambda: result.append(self._capture_read(path)))
        worker.start()
        worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(result[0], 'evidence leaf is not regular')

    @staticmethod
    def _capture_read(path):
        try:
            evidence._read(path, 10)
        except ValueError as error:
            return str(error)

    def test_snapshot_transfer_returns_complete_records(self):
        raw, rows, digest, digests, records = evidence.snapshot_transfer(self.state)
        row = self._row()
        self.assertEqual(digest, evidence.canonical_index_digest(rows))
        transcript = self.reference['transcript_path']
        identity = self.reference['identity_path']
        self.assertEqual(records, {transcript: row, identity: row})
        self.assertEqual(digests, {
            transcript: row['transcript_sha256'],
            identity: row['identity_sha256'],
        })
        self.assertEqual(len(raw), (self.state / 'evidence/index.sqlite3').stat().st_size)

    def test_tuple_maps_return_canonical_member_order(self):
        second = evidence.publish(self.state, 7, HEAD, 'later', b'later transcript\n')
        rows = [self._row_for_run('later'), self._row_for_run('gate')]
        digests = evidence.tuple_digests(rows)
        records = evidence.tuple_records(rows)
        self.assertEqual(list(digests), [
            self.reference['transcript_path'],
            self.reference['identity_path'],
            second['transcript_path'],
            second['identity_path'],
        ])
        self.assertEqual(list(records), list(digests))
        self.assertEqual(records[second['identity_path']], self._row_for_run('later'))

    def _row_for_run(self, run):
        connection = sqlite3.connect(self.state / 'evidence/index.sqlite3')
        values = connection.execute(
            'SELECT pr, head, run, transcript_sha256, identity_sha256 FROM evidence WHERE run = ?',
            (run,),
        ).fetchone()
        connection.close()
        return dict(zip(('pr', 'head', 'run', 'transcript_sha256', 'identity_sha256'), values))

    def test_snapshot_transfer_describes_each_pr_once_with_same_results(self):
        evidence.publish(self.state, 7, HEAD, 'second', b'second transcript\n')
        evidence.publish(self.state, 8, 'b' * 40, 'gate', b'another transcript\n')
        expected = evidence.snapshot_transfer(self.state)
        with patch.object(
            evidence, 'describe_index_group', wraps=evidence.describe_index_group
        ) as describe:
            actual = evidence.snapshot_transfer(self.state)
        self.assertEqual(actual[1:], expected[1:])
        self.assertEqual(describe.call_count, 2)
        self.assertEqual(sorted(call.args[1] for call in describe.call_args_list), [7, 8])

    def test_snapshot_transfer_cleans_temporary_snapshot_on_success_and_failure(self):
        evidence.snapshot_transfer(self.state)
        self.assertEqual(list(self.state.glob('.snapshot-index-*')), [])
        with patch.object(evidence, 'snapshot_index', side_effect=ValueError('fail')):
            with self.assertRaises(ValueError):
                evidence.snapshot_transfer(self.state)
        self.assertEqual(list(self.state.glob('.snapshot-index-*')), [])

    def test_snapshot_index_uses_sqlite_backup_for_committed_view(self):
        source = sqlite3.connect(self.state / 'evidence/index.sqlite3')
        source.execute('PRAGMA journal_mode=WAL')
        source.execute('INSERT INTO evidence VALUES (?, ?, ?, ?, ?)',
                       (8, 'b' * 40, 'other', 'c' * 64, 'd' * 64))
        source.commit()
        destination = self.state / 'snapshot.sqlite3'
        raw, rows = evidence.snapshot_index(self.state, destination)
        self.assertEqual(len(rows), 2)
        self.assertEqual([row['pr'] for row in rows], [7, 8])
        self.assertEqual(raw, destination.read_bytes())
        source.close()

    def test_snapshot_transfer_handles_uri_special_characters(self):
        state = Path(self.temp.name) / 'st#a?b%20 c'
        state.mkdir()
        evidence.publish(state, 9, 'c' * 40, 'gate', b'special path\n')
        self.assertTrue(evidence.snapshot_transfer(state)[0])

    def test_snapshot_transfer_refuses_missing_index_and_cleans_temp(self):
        (self.state / 'evidence/index.sqlite3').unlink()
        self.error(lambda: evidence.snapshot_transfer(self.state), 'invalid evidence index snapshot')
        self.assertEqual(list(self.state.glob('.snapshot-index-*')), [])

    def test_state_generation_snapshot_without_index_keeps_optional_behavior(self):
        empty = Path(self.temp.name) / 'empty'
        empty.mkdir()
        self.assertIsNotNone(state_generation.snapshot(empty))

    def test_resolve_keeps_missing_record_refusal(self):
        self.error(lambda: evidence.resolve(self.state, 99, HEAD, 'gate'), 'indexed evidence missing')

    def test_resolve_rejects_identity_over_limit(self):
        path = self.state / self.reference['identity_path']
        path.write_bytes(b' ' * 4097)
        self.error(lambda: evidence.resolve(self.state, 7, HEAD, 'gate'), 'evidence leaf oversized')

    def test_snapshot_index_refuses_malformed_database(self):
        (self.state / 'evidence/index.sqlite3').write_bytes(b'bad')
        self.error(lambda: evidence.snapshot_index(self.state, self.state / 'out'),
                   'invalid evidence index snapshot')

    def test_snapshot_index_refuses_integrity_failure(self):
        real_connect = sqlite3.connect

        class ConnectionProxy:
            def __init__(self, connection):
                self.connection = connection

            def backup(self, target):
                self.connection.backup(target.connection)

            def execute(self, sql, *args):
                if sql == 'PRAGMA integrity_check':
                    return BrokenResult()
                return self.connection.execute(sql, *args)

            def close(self):
                self.connection.close()

        class BrokenResult:
            @staticmethod
            def fetchone():
                return ('broken',)

        def connect(database, **kwargs):
            return ConnectionProxy(real_connect(database, **kwargs))

        with patch('sqlite3.connect', side_effect=connect):
            self.error(lambda: evidence.snapshot_index(self.state, self.state / 'out'),
                       'invalid evidence index snapshot')

    def test_snapshot_index_refuses_invalid_row(self):
        conn = sqlite3.connect(self.state / 'evidence/index.sqlite3')
        conn.execute('UPDATE evidence SET pr=0')
        conn.commit()
        conn.close()
        self.error(lambda: evidence.snapshot_index(self.state, self.state / 'out'),
                   'invalid evidence index row')

    def test_snapshot_index_refuses_symlink_source(self):
        source = self.state / 'evidence/index.sqlite3'
        target = self.state / 'copy'
        source.rename(target)
        source.symlink_to(target)
        self.error(lambda: evidence.snapshot_index(self.state, self.state / 'out'),
                   'invalid evidence index snapshot')

    def test_snapshot_index_refuses_symlinked_evidence_directory(self):
        external = self._external_evidence_directory()
        self._replace_evidence_with_symlink(external)
        self.error(lambda: evidence.snapshot_index(self.state, self.state / 'out'),
                   'invalid evidence index snapshot')

    def test_snapshot_index_refuses_symlinked_state_ancestor(self):
        alias = Path(self.temp.name) / 'state-alias'
        alias.symlink_to(self.state, target_is_directory=True)
        self.error(lambda: evidence.snapshot_index(alias, self.state / 'out'),
                   'invalid evidence index snapshot')

    def test_snapshot_transfer_refuses_empty_external_index(self):
        external = self._external_evidence_directory()
        with sqlite3.connect(external / 'index.sqlite3') as connection:
            connection.execute('DELETE FROM evidence')
        self._replace_evidence_with_symlink(external)
        self.error(lambda: evidence.snapshot_transfer(self.state),
                   'invalid evidence index snapshot')
        self.assertEqual(list(self.state.glob('.snapshot-index-*')), [])

    def test_snapshot_index_refuses_dangling_source_symlink(self):
        source = self.state / 'evidence/index.sqlite3'
        source.unlink()
        source.symlink_to(self.state / 'missing')
        self.error(lambda: evidence.snapshot_index(self.state, self.state / 'out'),
                   'invalid evidence index snapshot')

    def test_snapshot_index_refuses_directory_source(self):
        source = self.state / 'evidence/index.sqlite3'
        source.unlink()
        source.mkdir()
        self.error(lambda: evidence.snapshot_index(self.state, self.state / 'out'),
                   'invalid evidence index snapshot')

    def test_snapshot_index_refuses_fifo_source_without_hanging(self):
        source = self.state / 'evidence/index.sqlite3'
        source.unlink()
        os.mkfifo(source)
        result = []
        worker = threading.Thread(target=lambda: result.append(self._capture_snapshot()))
        worker.start()
        worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(result[0], 'invalid evidence index snapshot')

    def _capture_snapshot(self):
        try:
            evidence.snapshot_index(self.state, self.state / 'out')
        except ValueError as error:
            return str(error)

    def _external_evidence_directory(self):
        external = Path(self.temp.name) / 'external-evidence'
        external.mkdir()
        shutil.copy(
            self.state / 'evidence/index.sqlite3', external / 'index.sqlite3'
        )
        return external

    def _replace_evidence_with_symlink(self, target):
        evidence_directory = self.state / 'evidence'
        evidence_directory.rename(self.state / 'evidence-local')
        evidence_directory.symlink_to(target, target_is_directory=True)

    def test_snapshot_index_refuses_hot_journal_under_claim_lock(self):
        (self.state / 'evidence/index.sqlite3-journal').touch()
        self.error(lambda: evidence.snapshot_index(self.state, self.state / 'out', claim_locked=True),
                   'immutable primary evidence snapshot has hot journal')

    def test_snapshot_index_refuses_hot_journal_symlink_under_claim_lock(self):
        (self.state / 'evidence/index.sqlite3-journal').symlink_to(self.state / 'absent')
        self.error(lambda: evidence.snapshot_index(self.state, self.state / 'out', claim_locked=True),
                   'immutable primary evidence snapshot has hot journal')

    def test_prepare_index_transfer_validates_canonical_digest_and_records(self):
        raw = (self.state / 'evidence/index.sqlite3').read_bytes()
        row = {'data': base64.b64encode(raw).decode(), 'sha256': evidence.canonical_index_digest([self._row()])}
        actual_raw, digests, records = evidence.prepare_index_transfer(row, self.state)
        indexed_row = self._row()
        self.assertEqual(actual_raw, raw)
        self.assertEqual(digests, {
            self.reference['transcript_path']: indexed_row['transcript_sha256'],
            self.reference['identity_path']: indexed_row['identity_sha256'],
        })
        self.assertEqual(records, {
            self.reference['transcript_path']: indexed_row,
            self.reference['identity_path']: indexed_row,
        })

    def _row(self):
        connection = sqlite3.connect(self.state / 'evidence/index.sqlite3')
        row = connection.execute('SELECT pr, head, run, transcript_sha256, identity_sha256 FROM evidence').fetchone()
        connection.close()
        return dict(zip(('pr', 'head', 'run', 'transcript_sha256', 'identity_sha256'), row))

    def test_transferred_rows_cleans_temporary_database_on_success_and_failure(self):
        raw = (self.state / 'evidence/index.sqlite3').read_bytes()
        evidence.transferred_rows(raw, self.state)
        self.assertEqual(list(self.state.glob('.transfer-index-*')), [])
        with self.assertRaises(ValueError):
            evidence.transferred_rows(b'bad', self.state)
        self.assertEqual(list(self.state.glob('.transfer-index-*')), [])

    def test_prepare_index_transfer_refuses_malformed_base64(self):
        self.error(lambda: evidence.prepare_index_transfer({'data': '!', 'sha256': ''}, self.state),
                   'invalid evidence index snapshot')

    def test_prepare_index_transfer_rejects_non_alphabet_base64(self):
        raw = (self.state / 'evidence/index.sqlite3').read_bytes()
        encoded = base64.b64encode(raw).decode()
        row = {'data': encoded[:5] + '!' + encoded[5:],
               'sha256': evidence.canonical_index_digest([self._row()])}
        self.error(lambda: evidence.prepare_index_transfer(row, self.state),
                   'invalid evidence index snapshot')

    def test_prepare_index_transfer_refuses_malformed_sqlite(self):
        row = {'data': base64.b64encode(b'bad').decode(), 'sha256': ''}
        self.error(lambda: evidence.prepare_index_transfer(row, self.state), 'invalid evidence index snapshot')

    def test_prepare_index_transfer_refuses_digest_mismatch(self):
        raw = (self.state / 'evidence/index.sqlite3').read_bytes()
        row = {'data': base64.b64encode(raw).decode(), 'sha256': '0' * 64}
        self.error(lambda: evidence.prepare_index_transfer(row, self.state),
                   'state content hash differs: evidence/index.sqlite3')

    def test_snapshot_transfer_refuses_missing_tuple(self):
        (self.state / self.reference['transcript_path']).unlink()
        self.error(lambda: evidence.snapshot_transfer(self.state), 'indexed evidence tuple incomplete or stale')

    def test_snapshot_transfer_refuses_stale_tuple(self):
        (self.state / self.reference['transcript_path']).write_bytes(b'changed')
        self.error(lambda: evidence.snapshot_transfer(self.state), 'indexed evidence tuple incomplete or stale')

    def test_snapshot_transfer_refuses_modified_valid_identity_as_stale(self):
        path = self.state / self.reference['identity_path']
        identity = json.loads(path.read_bytes())
        identity['head'] = 'b' * 40
        path.write_text(json.dumps(identity))
        self.error(lambda: evidence.snapshot_transfer(self.state),
                   'indexed evidence tuple incomplete or stale')

    def test_snapshot_transfer_refuses_malformed_identity_as_invalid_row(self):
        path = self.state / self.reference['identity_path']
        for raw in (b'{', b'[1]'):
            with self.subTest(raw=raw):
                path.write_bytes(raw)
                self.error(lambda: evidence.snapshot_transfer(self.state),
                           'invalid evidence index row')

    def test_snapshot_transfer_refuses_tuple_symlink(self):
        path = self.state / self.reference['transcript_path']
        path.unlink()
        path.symlink_to(self.state / 'replacement')
        self._member_refusal(path)

    def test_snapshot_transfer_refuses_dangling_tuple_symlink(self):
        path = self.state / self.reference['transcript_path']
        path.unlink()
        path.symlink_to(self.state / 'missing')
        self._member_refusal(path)

    def test_snapshot_transfer_refuses_directory_tuple(self):
        path = self.state / self.reference['transcript_path']
        path.unlink()
        path.mkdir()
        self._member_refusal(path)

    def _member_refusal(self, path):
        name = path.relative_to(self.state).as_posix()
        self.error(lambda: evidence.snapshot_transfer(self.state), 'invalid indexed evidence tuple: ' + name)

    def test_snapshot_transfer_refuses_fifo_tuple_without_hanging(self):
        path = self.state / self.reference['transcript_path']
        path.unlink()
        os.mkfifo(path)
        result = []
        worker = threading.Thread(target=lambda: result.append(self._capture_transfer()))
        worker.start()
        worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertTrue(result[0].startswith('invalid indexed evidence tuple: '))

    def _capture_transfer(self):
        try:
            evidence.snapshot_transfer(self.state)
        except ValueError as error:
            return str(error)

    def test_identity_exact_cap_is_accepted(self):
        self.assertEqual(evidence._read(self._write_leaf(b'a' * 4096), 4096), b'a' * 4096)

    def test_identity_cap_plus_one_refuses(self):
        self.error(lambda: evidence._read(self._write_leaf(b'a' * 4097), 4096), 'evidence leaf oversized')

    def _write_leaf(self, raw):
        path = self.state / 'identity'
        path.write_bytes(raw)
        return path

    def test_transcript_exact_cap_is_accepted(self):
        path = self._write_leaf(b'a' * evidence.TRANSCRIPT_LIMIT)
        self.assertEqual(len(evidence._read(path, evidence.TRANSCRIPT_LIMIT)), evidence.TRANSCRIPT_LIMIT)

    def test_transcript_cap_plus_one_refuses(self):
        path = self._write_leaf(b'a' * (evidence.TRANSCRIPT_LIMIT + 1))
        self.error(lambda: evidence._read(path, evidence.TRANSCRIPT_LIMIT), 'evidence leaf oversized')

    def test_snapshot_transfer_accepts_identity_exact_cap(self):
        raw = self._padded_identity(evidence.IDENTITY_LIMIT)
        self.assertEqual(len(raw), evidence.IDENTITY_LIMIT)
        result = evidence.snapshot_transfer(self.state)
        self.assertEqual(result[3][self.reference['identity_path']], hashlib.sha256(raw).hexdigest())

    def test_snapshot_transfer_maps_identity_cap_plus_one_to_member(self):
        self._padded_identity(evidence.IDENTITY_LIMIT + 1)
        self._member_refusal(self.state / self.reference['identity_path'])

    def test_snapshot_transfer_accepts_transcript_exact_cap(self):
        self._replace_transcript(b'a' * evidence.TRANSCRIPT_LIMIT)
        result = evidence.snapshot_transfer(self.state)
        self.assertEqual(
            result[3][self.reference['transcript_path']],
            hashlib.sha256(b'a' * evidence.TRANSCRIPT_LIMIT).hexdigest(),
        )

    def test_snapshot_transfer_maps_transcript_cap_plus_one_to_member(self):
        self._replace_transcript(b'a' * (evidence.TRANSCRIPT_LIMIT + 1))
        self._member_refusal(self.state / self.reference['transcript_path'])

    def _padded_identity(self, size):
        path = self.state / self.reference['identity_path']
        raw = path.read_bytes()
        updated = raw + b' ' * (size - len(raw))
        path.write_bytes(updated)
        self._update_index_digest('identity_sha256', hashlib.sha256(updated).hexdigest())
        return updated

    def _replace_transcript(self, raw):
        path = self.state / self.reference['transcript_path']
        path.write_bytes(raw)
        transcript_digest = hashlib.sha256(raw).hexdigest()
        identity_path = self.state / self.reference['identity_path']
        identity = json.loads(identity_path.read_bytes())
        identity['transcript_sha256'] = transcript_digest
        identity_raw = json.dumps(identity, separators=(',', ':')).encode()
        identity_path.write_bytes(identity_raw)
        self._update_index_digest('transcript_sha256', transcript_digest)
        self._update_index_digest('identity_sha256', hashlib.sha256(identity_raw).hexdigest())

    def _update_index_digest(self, column, digest):
        connection = sqlite3.connect(self.state / 'evidence/index.sqlite3')
        connection.execute('UPDATE evidence SET ' + column + ' = ?', (digest,))
        connection.commit()
        connection.close()

    def test_identity_invalid_utf8_inside_json_string_and_valid_twin(self):
        self.error(lambda: evidence._json(b'{"x":"a\xffb"}'), 'invalid evidence JSON')
        self.assertEqual(evidence._json(b'{"x":"axb"}'), {'x': 'axb'})

    def test_identity_utf16_refuses(self):
        self.error(lambda: evidence._json('{"x":"axb"}'.encode('utf-16')), 'invalid evidence JSON')

    def test_identity_nonobject_roots_refuse(self):
        for raw in (b'[1]', b'null'):
            self.error(lambda: evidence._validate_tuple_member(
                self.reference['identity_path'], raw, self._row()
            ), 'invalid evidence index row')

    def test_identity_deep_nesting_refuses_without_recursion_error(self):
        deep_identity = b'[' * 2000 + b'0' + b']' * 2000
        self.error(lambda: evidence._validate_tuple_member(
            self.reference['identity_path'], deep_identity, self._row()
        ), 'invalid evidence index row')
        self.error(lambda: evidence._json(b'[' * 100000 + b'0' + b']' * 100000),
                   'invalid evidence JSON')

    def test_limit_constants_match_literals(self):
        self.assertEqual(evidence.IDENTITY_LIMIT, 4096)
        self.assertEqual(evidence.TRANSCRIPT_LIMIT, 33554432)

    def test_snapshot_index_resolves_relative_state_path(self):
        previous = Path.cwd()
        os.chdir(self.temp.name)
        try:
            raw, rows = evidence.snapshot_index(Path('state'), Path(self.temp.name) / 'relative.sqlite')
            self.assertTrue(raw)
            self.assertEqual(len(rows), 1)
        finally:
            os.chdir(previous)

    def test_snapshot_transfer_failed_transfer_leaves_no_temporary_file(self):
        (self.state / self.reference['identity_path']).unlink()
        with self.assertRaises(ValueError):
            evidence.snapshot_transfer(self.state)
        self.assertEqual(list(self.state.glob('.snapshot-index-*')), [])

    def test_snapshot_transfer_maps_permission_error_to_member(self):
        path = self.state / self.reference['transcript_path']
        with patch.object(evidence, '_read', side_effect=PermissionError()):
            self._member_refusal(path)

    def test_snapshot_transfer_maps_symlink_loop_error_to_member(self):
        path = self.state / self.reference['transcript_path']
        with patch.object(evidence, '_read', side_effect=OSError(40, 'loop')):
            self._member_refusal(path)

    def test_snapshot_transfer_maps_not_a_directory_to_member(self):
        path = self.state / self.reference['transcript_path']
        with patch.object(evidence, '_read', side_effect=NotADirectoryError()):
            self._member_refusal(path)

    def test_snapshot_transfer_maps_non_directory_component_to_member(self):
        path = self.state / self.reference['transcript_path']
        safe_tree = evidence._safe_tree

        def refuse_member(state, target):
            if target == self.state / 'evidence/index.sqlite3':
                return safe_tree(state, target)
            raise ValueError('evidence component is not a directory')

        with patch.object(evidence, '_safe_tree', side_effect=refuse_member):
            self._member_refusal(path)

    def test_snapshot_transfer_passes_claim_locked_to_snapshot_index(self):
        with patch.object(evidence, 'snapshot_index', wraps=evidence.snapshot_index) as snapshot:
            evidence.snapshot_transfer(self.state, claim_locked=True)
        self.assertTrue(snapshot.call_args.kwargs['claim_locked'])
