# LIBRARY_ADMISSION: JSON transport | Python@3.12 stdlib json | loads, dumps |
#   Python Library Reference checked 2026-11-26 | sup/tests/test_primary_evidence_index.py
# LIBRARY_ADMISSION: subprocess transport | Python@3.12 stdlib subprocess/sys |
#   run(argv), sys.executable | Python Library Reference checked 2026-11-26 | sup/tests/test_primary_evidence_index.py
# LIBRARY_ADMISSION: threads and timing | Python@3.12 stdlib threading/time |
#   Thread, Event, sleep | Python Library Reference checked 2026-11-26 | sup/tests/test_primary_evidence_index.py
# LIBRARY_ADMISSION: database mutation fixtures | Python@3.12 stdlib sqlite3 |
#   connect, parameterized execute |
#   Python Library Reference checked 2026-11-26 | sup/tests/test_primary_evidence_index.py
# LIBRARY_ADMISSION: in-process CLI capture | Python@3.12 stdlib runpy/contextlib |
#   run_path, redirect_stderr | Python 3.12 Library Reference checked 2026-11-26 |
#   sup/tests/test_primary_evidence_index.py
"""Regression coverage for indexed immutable primary evidence."""
import base64
import contextlib
import io
import json
import os
import runpy
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'sup'))
from primary_evidence_parts import evidence
import primary_evidence


HEAD = 'a' * 40


class PrimaryEvidenceIndexTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.state = Path(self.temp.name) / 'state'
        self.state.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def publish(self, run='gate', raw=b'passing gate transcript\n'):
        return evidence.publish(self.state, 17, HEAD, run, raw)

    def test_publish_and_resolve_return_validated_evidence(self):
        reference = self.publish()
        resolved = evidence.resolve(self.state, 17, HEAD, 'gate')
        self.assertEqual(resolved['reference'], reference)
        self.assertEqual(base64.b64decode(resolved['transcript_b64']), b'passing gate transcript\n')
        self.assertEqual(set(reference), {
            'schema', 'pr', 'head', 'run', 'transcript_path', 'identity_path',
            'transcript_sha256', 'identity_sha256',
        })

    def test_exact_replay_repairs_missing_files(self):
        self.publish()
        transcript = self.state / 'evidence' / '17' / HEAD / 'gate' / 'transcript.md'
        transcript.unlink()
        self.publish()
        self.assertEqual(transcript.read_bytes(), b'passing gate transcript\n')

    def test_publish_interrupted_between_tuple_replaces_refuses_resolve_until_replay(self):
        self.publish('first', b'first transcript\n')
        self.publish('second', b'second transcript\n')
        transcript = self.state / 'evidence' / '17' / HEAD / 'second' / 'transcript.md'
        identity = transcript.with_name('identity.json')
        transcript.unlink()
        identity.unlink()
        real_replace = os.replace
        calls = []

        def interrupted(source, destination):
            real_replace(source, destination)
            calls.append(destination)
            if len(calls) == 1:
                raise OSError('injected replacement interruption')

        with patch.object(evidence.os, 'replace', side_effect=interrupted):
            with self.assertRaisesRegex(OSError, 'injected replacement'):
                self.publish('second', b'second transcript\n')
        with self.assertRaisesRegex(ValueError, 'indexed evidence tuple incomplete or stale'):
            evidence.resolve(self.state, 17, HEAD, 'second')
        transcript_bytes = transcript.read_bytes()
        self.publish('second', b'second transcript\n')
        self.assertEqual(transcript.read_bytes(), transcript_bytes)
        self.assertEqual(base64.b64decode(evidence.resolve(
            self.state, 17, HEAD, 'second')['transcript_b64']), b'second transcript\n')

    def test_resolve_refuses_changed_indexed_tuple(self):
        self.publish()
        transcript = self.state / 'evidence' / '17' / HEAD / 'gate' / 'transcript.md'
        transcript.write_bytes(b'changed transcript\n')
        with self.assertRaisesRegex(ValueError, 'indexed evidence tuple incomplete or stale'):
            evidence.resolve(self.state, 17, HEAD, 'gate')

    def test_identity_rejects_head_newline(self):
        with self.assertRaisesRegex(ValueError, 'invalid head'):
            evidence.publish(self.state, 17, HEAD + '\n', 'gate', b'transcript')

    def test_identity_requires_integer_pr(self):
        with self.assertRaisesRegex(ValueError, 'invalid PR'):
            evidence.publish(self.state, 17.0, HEAD, 'gate', b'transcript')

    def test_json_duplicate_keys_refuse(self):
        with self.assertRaisesRegex(ValueError, 'duplicate JSON key'):
            evidence._json(b'{"version":1,"version":1}')

    def test_concurrent_publish_keeps_distinct_runs(self):
        errors = []

        def writer(run):
            try:
                evidence.publish(self.state, 17, HEAD, run, run.encode())
            except Exception as error:
                errors.append(error)

        workers = [threading.Thread(target=writer, args=(f'run-{index}',)) for index in range(2)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join()
        self.assertEqual(errors, [])
        self.assertEqual(evidence.resolve(self.state, 17, HEAD, 'run-0')['reference']['run'], 'run-0')
        self.assertEqual(evidence.resolve(self.state, 17, HEAD, 'run-1')['reference']['run'], 'run-1')

    def test_one_hundred_first_tuple_refuses_without_change(self):
        for index in range(100):
            evidence.publish(self.state, 17, HEAD, f'run-{index}', b'transcript')
        with self.assertRaisesRegex(ValueError, 'tuple limit'):
            evidence.publish(self.state, 17, HEAD, 'run-100', b'transcript')
        with sqlite3.connect(self.state / 'evidence' / 'index.sqlite3') as connection:
            self.assertEqual(connection.execute('SELECT count(*) FROM evidence').fetchone()[0], 100)
        self.assertFalse((self.state / 'evidence' / '17' / HEAD / 'run-100').exists())

    def test_exact_replay_accepts_orphan_tuple_directory(self):
        directory = self.state / 'evidence' / '17' / HEAD / 'gate'
        directory.mkdir(parents=True)
        transcript = b'passing gate transcript\n'
        transcript_digest = evidence._digest(transcript)
        identity = {
            'version': 1, 'pr': 17, 'head': HEAD, 'run': 'gate',
            'transcript_sha256': transcript_digest,
        }
        identity_bytes = (json.dumps(identity, sort_keys=True, separators=(',', ':')) + '\n').encode()
        (directory / 'transcript.md').write_bytes(transcript)
        (directory / 'identity.json').write_bytes(identity_bytes)
        self.publish()
        self.assertEqual(evidence.resolve(self.state, 17, HEAD, 'gate')['reference']['run'], 'gate')

    def test_exact_replay_refuses_conflicting_orphan_tuple_file(self):
        directory = self.state / 'evidence' / '17' / HEAD / 'gate'
        directory.mkdir(parents=True)
        (directory / 'transcript.md').write_bytes(b'conflicting transcript\n')
        with self.assertRaisesRegex(ValueError, 'conflict'):
            self.publish()

    def test_publish_under_claim_mutex_does_not_relock(self):
        with patch.object(evidence, 'claim_mutex', side_effect=AssertionError('relocked')):
            evidence.publish(self.state, 17, HEAD, 'gate', b'transcript', claim_locked=True)

    def test_publish_acquires_claim_mutex_when_not_held(self):
        held = threading.Event()
        release = threading.Event()
        completed = threading.Event()
        errors = []

        def holder():
            with evidence.claim_mutex(self.state):
                held.set()
                release.wait(2)

        def writer():
            try:
                evidence.publish(self.state, 17, HEAD, 'gate', b'transcript')
            except Exception as error:
                errors.append(error)
            finally:
                completed.set()

        lock_thread = threading.Thread(target=holder)
        lock_thread.start()
        self.assertTrue(held.wait(1))
        write_thread = threading.Thread(target=writer)
        write_thread.start()
        time.sleep(0.1)
        self.assertFalse(completed.is_set())
        release.set()
        lock_thread.join(2)
        write_thread.join(2)
        self.assertTrue(completed.is_set())
        self.assertEqual(errors, [])
        self.assertEqual(evidence.resolve(self.state, 17, HEAD, 'gate')['reference']['run'], 'gate')

    def test_publish_persists_new_directory_chain_before_commit(self):
        durable_calls = []
        real_ensure = evidence.ensure_durable_directory
        real_connect = evidence._connect
        test_case = self

        def ensure(state, path):
            durable_calls.append(Path(path))
            real_ensure(state, path)

        class ConnectionSpy:
            def __init__(self, connection):
                self.connection = connection

            @property
            def in_transaction(self):
                return self.connection.in_transaction

            def execute(self, sql, *args):
                if sql == 'COMMIT':
                    test_case.assertEqual(
                        durable_calls,
                        [test_case.state / 'evidence' / '17' / HEAD / 'gate'],
                    )
                return self.connection.execute(sql, *args)

            def close(self):
                self.connection.close()

        def connect(state):
            return ConnectionSpy(real_connect(state))

        with patch.object(evidence, 'ensure_durable_directory', side_effect=ensure):
            with patch.object(evidence, '_connect', side_effect=connect):
                self.publish()

    def test_cli_oversized_transcript_refuses_before_publish_for_file_and_stdin(self):
        oversized = b'x' * (evidence.TRANSCRIPT_LIMIT + 1)
        transcript_path = self.state.parent / 'oversized-transcript.md'
        transcript_path.write_bytes(oversized)
        for source in (str(transcript_path), '-'):
            with self.subTest(source=source):
                state = self.state / ('stdin' if source == '-' else 'file')
                state.mkdir()
                result = subprocess.run(
                    [sys.executable, '-B', str(ROOT / 'sup' / 'primary_evidence.py'), 'publish',
                     str(state), '17', HEAD, 'gate', source],
                    input=oversized if source == '-' else None,
                    capture_output=True,
                    env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'),
                )
                self.assertEqual(result.returncode, 1)
                self.assertIn(b'transcript oversized', result.stderr)
                self.assertFalse((state / 'evidence').exists())

    def test_cli_transcript_reader_bounds_file_and_stdin(self):
        class ReadSpy:
            def __init__(self, stream):
                self.stream = stream
                self.sizes = []

            def read(self, size=-1):
                self.sizes.append(size)
                return self.stream.read(size)

        transcript_path = self.state.parent / 'bounded-transcript.md'
        transcript_path.write_bytes(b'transcript')
        file_stream = ReadSpy(transcript_path.open('rb'))
        stdin_stream = ReadSpy(io.BytesIO(b'transcript'))
        try:
            self.assertEqual(primary_evidence.read_transcript(file_stream), b'transcript')
            self.assertEqual(primary_evidence.read_transcript(stdin_stream), b'transcript')
        finally:
            file_stream.stream.close()
        self.assertEqual(file_stream.sizes, [evidence.TRANSCRIPT_LIMIT + 1])
        self.assertEqual(stdin_stream.sizes, [evidence.TRANSCRIPT_LIMIT + 1])

    def test_cli_entry_bounds_oversized_file_and_stdin_before_publish(self):
        class BoundedReadSpy:
            def __init__(self, raw):
                self.stream = io.BytesIO(raw)
                self.sizes = []

            def read(self, size=-1):
                self.sizes.append(size)
                if size < 0 or size > evidence.TRANSCRIPT_LIMIT + 1:
                    raise AssertionError(f'unbounded transcript read: {size}')
                return self.stream.read(size)

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc_value, traceback):
                self.stream.close()

        class StdinSpy:
            def __init__(self, stream):
                self.buffer = stream

        oversized = b'x' * (evidence.TRANSCRIPT_LIMIT + 1)
        transcript_path = self.state.parent / 'bounded-cli-transcript.md'
        transcript_path.write_bytes(oversized)
        for source in (str(transcript_path), '-'):
            with self.subTest(source=source):
                state = self.state / ('stdin-entry' if source == '-' else 'file-entry')
                state.mkdir()
                stream = BoundedReadSpy(oversized)
                real_open = Path.open

                def guarded_open(path, *args, **kwargs):
                    if path == transcript_path:
                        return stream
                    return real_open(path, *args, **kwargs)

                argv = [str(ROOT / 'sup' / 'primary_evidence.py'), 'publish', str(state),
                        '17', HEAD, 'gate', source]
                stderr = io.StringIO()
                with patch.object(sys, 'argv', argv):
                    with patch.object(Path, 'open', guarded_open):
                        with patch.object(Path, 'read_bytes', side_effect=AssertionError(
                                'Path.read_bytes must not read CLI transcripts')):
                            with patch.object(sys, 'stdin', StdinSpy(stream)):
                                with patch.object(evidence, 'publish') as publish:
                                    with contextlib.redirect_stderr(stderr):
                                        with self.assertRaises(SystemExit) as exit_result:
                                            runpy.run_path(str(ROOT / 'sup' / 'primary_evidence.py'),
                                                           run_name='__main__')
                self.assertEqual(exit_result.exception.code, 1)
                self.assertEqual(stderr.getvalue(), 'transcript oversized\n')
                self.assertEqual(stream.sizes, [evidence.TRANSCRIPT_LIMIT + 1])
                publish.assert_not_called()
                self.assertFalse((state / 'evidence').exists())

    def test_cli_rejects_noncanonical_pr(self):
        result = subprocess.run(
            [sys.executable, '-B', str(ROOT / 'sup' / 'primary_evidence.py'), 'publish',
             str(self.state), '0123', HEAD, 'gate', '-'],
            input=b'transcript', capture_output=True, env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'),
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn(b'invalid PR', result.stderr)

    def test_symlinked_tuple_component_refuses(self):
        for component in ('S', 'PR', 'head', 'run', 'database'):
            with self.subTest(component=component):
                state = Path(self.temp.name) / f'state-{component}'
                state.mkdir()
                outside = Path(self.temp.name) / f'outside-{component}'
                outside.mkdir()
                if component == 'S':
                    state.rmdir()
                    state.symlink_to(outside, target_is_directory=True)
                elif component == 'PR':
                    (state / 'evidence').mkdir()
                    (state / 'evidence' / '17').symlink_to(outside, target_is_directory=True)
                elif component == 'head':
                    (state / 'evidence' / '17').mkdir(parents=True)
                    (state / 'evidence' / '17' / HEAD).symlink_to(outside, target_is_directory=True)
                elif component == 'run':
                    (state / 'evidence' / '17' / HEAD).mkdir(parents=True)
                    (state / 'evidence' / '17' / HEAD / 'gate').symlink_to(
                        outside, target_is_directory=True)
                else:
                    (state / 'evidence').mkdir()
                    (state / 'evidence' / 'index.sqlite3').symlink_to(outside / 'index.sqlite3')
                with self.assertRaisesRegex(ValueError, 'symlink'):
                    evidence.publish(state, 17, HEAD, 'gate', b'transcript')
                self.assertEqual(list(outside.iterdir()), [])

    def test_existing_tuple_is_never_replaced(self):
        self.publish()
        path = self.state / 'evidence' / '17' / HEAD / 'gate' / 'transcript.md'
        path.write_bytes(b'conflicting bytes')
        with self.assertRaisesRegex(ValueError, 'conflict'):
            self.publish()
        self.assertEqual(path.read_bytes(), b'conflicting bytes')

    def test_database_row_schema_rejects_extra_or_mistyped_fields(self):
        self.publish()
        database = self.state / 'evidence' / 'index.sqlite3'
        with sqlite3.connect(database) as connection:
            connection.execute("UPDATE evidence SET transcript_sha256='x'")
        with self.assertRaises(evidence.jsonschema.ValidationError):
            evidence.resolve(self.state, 17, HEAD, 'gate')
        with self.assertRaises(evidence.jsonschema.ValidationError):
            evidence.publish(self.state, 17, HEAD, 'another', b'transcript')

    def test_resolve_cli_prints_validated_json(self):
        self.publish()
        result = subprocess.run(
            [sys.executable, '-B', str(ROOT / 'sup' / 'primary_evidence.py'), 'resolve',
             str(self.state), '17', HEAD, 'gate'],
            capture_output=True, text=True, env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(result.stdout)
        self.assertEqual(base64.b64decode(payload['transcript_b64']), b'passing gate transcript\n')


if __name__ == '__main__':
    unittest.main()
