"""Regression coverage for indexed immutable primary evidence."""
import base64
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'sup'))
from primary_evidence_parts import evidence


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
        real_replace = os.replace
        calls = []

        def interrupted(source, destination):
            real_replace(source, destination)
            calls.append(destination)
            if len(calls) == 1:
                raise OSError('injected replacement interruption')

        with patch.object(evidence.os, 'replace', side_effect=interrupted):
            with self.assertRaisesRegex(OSError, 'injected replacement'):
                self.publish()
        with self.assertRaisesRegex(ValueError, 'indexed evidence missing'):
            evidence.resolve(self.state, 17, HEAD, 'gate')
        self.publish()
        self.assertEqual(base64.b64decode(
            evidence.resolve(self.state, 17, HEAD, 'gate')['transcript_b64']),
            b'passing gate transcript\n')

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
        import sqlite3
        with sqlite3.connect(self.state / 'evidence' / 'index.sqlite3') as connection:
            self.assertEqual(connection.execute('SELECT count(*) FROM evidence').fetchone()[0], 100)

    def test_exact_replay_accepts_orphan_tuple_directory(self):
        directory = self.state / 'evidence' / '17' / HEAD / 'gate'
        directory.mkdir(parents=True)
        self.publish()
        self.assertEqual(evidence.resolve(self.state, 17, HEAD, 'gate')['reference']['run'], 'gate')

    def test_publish_under_claim_mutex_does_not_relock(self):
        with patch.object(evidence, 'claim_mutex', side_effect=AssertionError('relocked')):
            evidence.publish(self.state, 17, HEAD, 'gate', b'transcript', claim_locked=True)

    def test_publish_acquires_claim_mutex_when_not_held(self):
        called = []
        context = evidence._null_context()

        def mutex(_state):
            called.append(True)
            return context

        with patch.object(evidence, 'claim_mutex', side_effect=mutex):
            evidence.publish(self.state, 17, HEAD, 'gate', b'transcript')
        self.assertEqual(called, [True])

    def test_cli_rejects_noncanonical_pr(self):
        result = subprocess.run(
            [sys.executable, '-B', str(ROOT / 'sup' / 'primary_evidence.py'), 'publish',
             str(self.state), '0123', HEAD, 'gate', '-'],
            input=b'transcript', capture_output=True, env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'),
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn(b'invalid PR', result.stderr)

    def test_symlinked_tuple_component_refuses(self):
        outside = Path(self.temp.name) / 'outside'
        outside.mkdir()
        evidence_root = self.state / 'evidence'
        evidence_root.symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, 'symlink'):
            self.publish()

    def test_existing_tuple_is_never_replaced(self):
        self.publish()
        path = self.state / 'evidence' / '17' / HEAD / 'gate' / 'transcript.md'
        path.write_bytes(b'conflicting bytes')
        with self.assertRaisesRegex(ValueError, 'conflict'):
            self.publish()
        self.assertEqual(path.read_bytes(), b'conflicting bytes')

    def test_database_row_schema_rejects_extra_or_mistyped_fields(self):
        with self.assertRaises(Exception):
            evidence.jsonschema.Draft202012Validator(evidence.ROW_SCHEMA).validate({
                'pr': True, 'head': HEAD, 'run': 'gate', 'transcript_sha256': 'x',
                'identity_sha256': 'y', 'extra': 1,
            })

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
