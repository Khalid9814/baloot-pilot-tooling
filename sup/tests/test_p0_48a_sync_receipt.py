"""Exact-release receipt admission at the central sync dispatcher."""
import io
import json
import os
from pathlib import Path
import shlex
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
import sync_dispatch
import sync_result as sr


class Input:
    def __init__(self, payload):
        self.buffer = io.BytesIO(payload)

    def read(self, size=-1):
        return self.buffer.read(size)


class CapturedSave(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)
        (self.state / '.claimlock.mutex').touch()
        self.pr = '481'
        self.revision = 'a' * 64
        self.generation = 'b' * 64
        self.row = {
            'version': 1,
            'attempt': 'd' * 32,
            'status': 'ok',
            'transport': 'complete',
            'converged': True,
            'deferred_names': [],
            'unresolved_prs': [],
            'installation': {},
            'observed_hashes': {},
            'observed': time.time(),
            'code_generation': self.generation,
            'state_revision': 'c' * 64,
            'pr_revisions': {self.pr: self.revision},
            'reason': '',
        }

    def invoke(self, program=None, args=None, row=None, transport_result=None):
        program = sync_dispatch.EXACT_SAVE_PY if program is None else program
        args = [self.pr, self.revision, self.generation] if args is None else args
        command = ' '.join(['python3', '-c', shlex.quote(program), *map(shlex.quote, args)])
        payload = row if isinstance(row, bytes) else json.dumps(
            self.row if row is None else row
        ).encode()
        stdin = Input(payload)
        with patch.object(sync_dispatch, '__file__', str(SUP / 'sync_dispatch.py')):
            with patch.object(sync_dispatch.sys, 'stdin', stdin):
                with patch.dict(os.environ, {'BALOOT_STATE': str(self.state)}):
                    with patch(
                        'cmdlink.source.read_cmdlink',
                        return_value="AP3_SYNC_PY=$(cat <<'PY'\nx\nPY\n)\n"
                        "AP3_CAPACITY_PY=$(cat <<'PY'\ny\nPY\n)",
                    ):
                        if transport_result is None:
                            return sync_dispatch.dispatch(command)
                        with patch('sync_result.transported', return_value=transport_result):
                            return sync_dispatch.dispatch(command)

    def test_valid_exact_save_admission(self):
        self.assertEqual(self.invoke(), 0)
        saved = json.loads((self.state / 'sync-result.json').read_text())
        self.assertEqual(saved, self.row)

    def publish_real(self):
        from unittest.mock import patch

        record = {'files': {}, 'authority': {}, 'revision': 'c' * 64}
        with patch('state_generation.snapshot', return_value=record):
            with patch.object(sr, 'outstanding', return_value=([], {})):
                row = sr.publish(self.state, 'ok', self.generation, pr=self.pr)
        self.revision = row['pr_revisions'][self.pr]
        return row

    def test_real_publisher_receipt_with_supersedes_admits(self):
        failure = {'version': 1, 'attempt': 'prior-failure', 'status': 'failed', 'reason': 'prior'}
        sr._append_history(self.state, failure, self.pr, None)

        row = self.publish_real()

        self.assertEqual(row['supersedes'], ['prior-failure'])
        self.assertNotIn('overflow_resolves', row)
        self.assertEqual(self.invoke(row=row), 0)

    def test_real_publisher_receipt_with_overflow_resolves_admits(self):
        previous = None
        for index in range(51):
            pr = self.pr if index == 0 else str(500 + index)
            previous = {
                'version': 1,
                'attempt': f'failure-{index}',
                'status': 'failed',
                'reason': 'prior',
            }
            sr._append_history(self.state, previous, pr, None)

        (self.state / 'sync-result.json').write_text(json.dumps(previous))
        (self.state / sr.HISTORY).unlink()

        row = self.publish_real()

        self.assertIn('failure-0', row['overflow_resolves'])
        self.assertEqual(row['supersedes'], [])
        self.assertEqual(self.invoke(row=row), 0)

    def test_exact_save_still_refuses_unknown_receipt_key(self):
        row = dict(self.row, unexpected='not admitted')

        with self.assertRaisesRegex(ValueError, 'invalid sync receipt'):
            self.invoke(row=row)

        self.assertFalse((self.state / 'sync-result.json').exists())

    def test_real_publisher_receipt_with_loosened_fields_is_refused(self):
        failure = {'version': 1, 'attempt': 'prior-failure', 'status': 'failed', 'reason': 'prior'}
        sr._append_history(self.state, failure, self.pr, None)
        row = self.publish_real()
        saved = (self.state / 'sync-result.json').read_bytes()
        first = row['history']['rows'][0]
        extra = dict(row['history'], rows=[dict(first, unexpected=1)])
        bad_status = dict(row['history'], rows=[dict(first, status='bogus')])
        variants = {
            'supersedes-string': dict(row, supersedes='prior-failure'),
            'history-row-extra-key': dict(row, history=extra),
            'history-row-bad-status': dict(row, history=bad_status),
        }
        for name, candidate in variants.items():
            with self.subTest(name=name):
                with self.assertRaisesRegex(ValueError, 'invalid sync receipt'):
                    self.invoke(row=candidate)
                self.assertEqual((self.state / 'sync-result.json').read_bytes(), saved)

    def test_release_receipt_must_match_exact_request(self):
        rows = (
            dict(self.row, code_generation='e' * 64),
            dict(self.row, pr_revisions={self.pr: 'f' * 64}),
        )
        for row in rows:
            with self.subTest(row=row), self.assertRaisesRegex(
                ValueError, 'differs from exact request'
            ):
                self.invoke(row=row)
        self.assertFalse((self.state / 'sync-result.json').exists())

    def test_captured_save_rejects_malformed_or_extra_argv(self):
        malformed = (
            ('0', self.revision, self.generation, 'invalid PR'),
            (self.pr, 'A' * 64, self.generation, 'invalid revision'),
            (self.pr, self.revision, 'g' * 64, 'invalid generation'),
        )
        for pr, revision, generation, message in malformed:
            args = [pr, revision, generation]
            with self.subTest(args=args), self.assertRaisesRegex(ValueError, message):
                self.invoke(args=args)

        extra = [self.pr, self.revision, self.generation, 'extra']
        with self.assertRaisesRegex(ValueError, 'invalid exact sync receipt arguments'):
            self.invoke(args=extra)

        alternate_programs = (
            'print("alternate")',
            sync_dispatch.EXACT_SAVE_PY + '\n# suffix',
        )
        for program in alternate_programs:
            with self.subTest(program=program[:30]), self.assertRaisesRegex(
                ValueError, 'unreviewed sync Python payload'
            ):
                self.invoke(program=program)

    def test_transport_verifier_is_required(self):
        with self.assertRaisesRegex(ValueError, 'invalid transported sync receipt'):
            self.invoke(transport_result=False)
        self.assertFalse((self.state / 'sync-result.json').exists())

    def test_expected_quarantine_runs_central_validation(self):
        row = dict(self.row, status='expected-quarantine', expected_quarantines={})
        with patch(
            'sync_result.validate_central_exception',
            side_effect=ValueError('central exception validation called'),
        ):
            with self.assertRaisesRegex(ValueError, 'central exception validation called'):
                self.invoke(row=row)
        self.assertFalse((self.state / 'sync-result.json').exists())

    def test_deferred_receipt_does_not_run_central_exception_validation(self):
        row = dict(self.row, status='deferred')
        with patch('sync_result.validate_central_exception') as validate:
            self.assertEqual(self.invoke(row=row), 0)
        validate.assert_not_called()

    def test_transport_status_refusal(self):
        row = dict(self.row, status='failed')
        with self.assertRaisesRegex(ValueError, 'invalid sync receipt'):
            self.invoke(row=row)

    def test_captured_save_rejects_duplicate_key_and_oversized_receipt(self):
        valid_json = json.dumps(self.row, separators=(',', ':'))
        duplicate = ('{"status":"ok",' + valid_json[1:]).encode()
        with self.assertRaisesRegex(ValueError, 'duplicate JSON key'):
            self.invoke(row=duplicate)

        valid_payload = json.dumps(self.row).encode()
        oversized = valid_payload + b' ' * (1024 * 1024 + 1 - len(valid_payload))
        self.assertGreater(len(oversized), 1024 * 1024)
        with self.assertRaisesRegex(ValueError, 'exceeds byte limit'):
            self.invoke(row=oversized)

    def test_periodic_receipt_still_requires_active_generation(self):
        self.assertNotIn('from pr_lifecycle import save;save(Path(', sync_dispatch.EXACT_SAVE_PY)
        program = 'from pr_lifecycle import save;save(Path("unused"))'
        command = 'python3 -c ' + shlex.quote(program)
        stdin = Input(json.dumps(self.row).encode())
        (self.state / '.claimlock.mutex').touch()
        with patch.object(sync_dispatch.sys, 'stdin', stdin):
            with patch.dict(os.environ, {'BALOOT_STATE': str(self.state)}):
                with patch(
                    'cmdlink.source.read_cmdlink',
                    return_value="AP3_SYNC_PY=$(cat <<'PY'\nx\nPY\n)\n"
                    "AP3_CAPACITY_PY=$(cat <<'PY'\ny\nPY\n)",
                ):
                    with patch(
                        'code_generation.source_generation',
                        return_value={'generation': 'd' * 64},
                    ):
                        with patch('sync_result.transported', return_value=False):
                            with self.assertRaisesRegex(ValueError, 'active source'):
                                sync_dispatch.dispatch(command)


if __name__ == '__main__':
    unittest.main()
