"""Exact-release receipt admission at the central sync dispatcher."""
import json
import os
from pathlib import Path
import shlex
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
import sync_dispatch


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
            'status': 'ok',
            'observed': 1,
            'code_generation': self.generation,
            'state_revision': 'c' * 64,
            'pr_revisions': {self.pr: self.revision},
            'deferred_names': [],
        }

    def invoke(self, program=None, args=None, row=None):
        program = sync_dispatch.EXACT_SAVE_PY if program is None else program
        args = [self.pr, self.revision, self.generation] if args is None else args
        command = ' '.join(['python3', '-c', shlex.quote(program), *map(shlex.quote, args)])
        class Input:
            buffer = None
        import io
        stdin = Input()
        payload = row if isinstance(row, bytes) else json.dumps(self.row if row is None else row).encode()
        stdin.buffer = io.BytesIO(payload)
        with patch.object(sync_dispatch, '__file__', str(SUP / 'sync_dispatch.py')):
            with patch.object(sync_dispatch.sys, 'stdin', stdin):
                with patch.dict(os.environ, {'BALOOT_STATE': str(self.state)}):
                    with patch('cmdlink.source.read_cmdlink', return_value='AP3_SYNC_PY=$(cat <<\'PY\'\nx\nPY\n)\nAP3_CAPACITY_PY=$(cat <<\'PY\'\ny\nPY\n)'):
                        with patch('sync_result.transported', return_value=True):
                            return sync_dispatch.dispatch(command)

    def test_valid_exact_save_admission(self):
        self.assertEqual(self.invoke(), 0)
        self.assertEqual(json.loads((self.state / 'sync-result.json').read_text()), self.row)

    def test_release_receipt_must_match_exact_request(self):
        for field, value in (('code_generation', 'd' * 64), ('pr_revisions', {self.pr: 'e' * 64})):
            row = dict(self.row)
            row[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.invoke(row=row)
        self.assertFalse((self.state / 'sync-result.json').exists())

    def test_captured_save_rejects_malformed_or_extra_argv(self):
        cases = (
            (None, [self.pr, self.revision, self.generation, 'extra']),
            (None, ['0', self.revision, self.generation]),
            (None, [self.pr, 'A' * 64, self.generation]),
            (None, [self.pr, self.revision, 'g' * 64]),
            ('print("alternate")', [self.pr, self.revision, self.generation]),
        )
        for program, args in cases:
            with self.subTest(args=args, program=program), self.assertRaises(ValueError):
                self.invoke(program=program, args=args)

    def test_captured_save_rejects_duplicate_key_and_oversized_receipt(self):
        with self.assertRaises(ValueError):
            self.invoke(row=b'{"status":"ok","status":"ok"}')
        with patch.object(sync_dispatch.sys, 'stdin') as stdin:
            import io
            stdin.buffer = io.BytesIO(b' ' * (1024 * 1024 + 1))
            with patch.dict(os.environ, {'BALOOT_STATE': str(self.state)}):
                with patch('cmdlink.source.read_cmdlink', return_value='AP3_SYNC_PY=$(cat <<\'PY\'\nx\nPY\n)\nAP3_CAPACITY_PY=$(cat <<\'PY\'\ny\nPY\n)'):
                    with self.assertRaises(ValueError):
                        sync_dispatch.dispatch('python3 -c ' + shlex.quote(sync_dispatch.EXACT_SAVE_PY) +
                                               f' {self.pr} {self.revision} {self.generation}')

    def test_periodic_receipt_still_requires_active_generation(self):
        self.assertNotIn('from pr_lifecycle import save;save(Path(', sync_dispatch.EXACT_SAVE_PY)
        program = 'from pr_lifecycle import save;save(Path("unused"))'
        command = 'python3 -c ' + shlex.quote(program)
        class Input:
            pass
        import io
        stdin = Input()
        stdin.buffer = io.BytesIO(json.dumps(self.row).encode())
        stdin.read = stdin.buffer.read
        with patch.object(sync_dispatch.sys, 'stdin', stdin):
            with patch('cmdlink.source.read_cmdlink', return_value='AP3_SYNC_PY=$(cat <<\'PY\'\nx\nPY\n)\nAP3_CAPACITY_PY=$(cat <<\'PY\'\ny\nPY\n)'):
                with patch('code_generation.source_generation', return_value={'generation': 'd' * 64}):
                    with patch('sync_result.transported', return_value=False):
                        with self.assertRaisesRegex(ValueError, 'active source'):
                            sync_dispatch.dispatch(command)

    def test_transport_status_refusal(self):
        row = dict(self.row, status='failed')
        with patch('sync_result.transported', return_value=False):
            with self.assertRaisesRegex(ValueError, 'invalid sync receipt'):
                self.invoke(row=row)


if __name__ == '__main__':
    unittest.main()
