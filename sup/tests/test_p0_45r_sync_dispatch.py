"""Allow only the two bounded owner ingress operations through sync dispatch."""
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import sys
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
import sync_dispatch


class OwnerDispatch(unittest.TestCase):
    def test_sync_dispatch_allowlist_refuses_unapproved_owner_operations(self):
        for operation in ('owner-worker-delete', 'owner-worker-submit extra',
                          'python3 /home/khalid/work/baloot-autopilot3/sup/sync_dispatch.py arbitrary'):
            with self.subTest(operation=operation), self.assertRaisesRegex(
                    ValueError, 'unreviewed sync operation'):
                sync_dispatch.dispatch(operation)

    def test_approved_forms_use_fixed_subprocess_argv_and_bounded_stdin(self):
        command = ('python3 /home/khalid/work/baloot-autopilot3/sup/sync_dispatch.py '
                   'owner-worker-submit')
        output = io.BytesIO()
        with patch.object(sync_dispatch.sys, 'stdin') as stdin:
            stdin.buffer.read.return_value = b'{}'
            with patch.object(sync_dispatch.sys, 'stdout') as stdout:
                stdout.buffer = output
                with patch.object(sync_dispatch.subprocess, 'run', return_value=type(
                        'Result', (), {'stdout': b'ok', 'stderr': b'', 'returncode': 0})()) as run:
                    self.assertEqual(sync_dispatch.dispatch(command), 0)
        self.assertEqual(output.getvalue(), b'ok')
        self.assertFalse(run.call_args.kwargs['shell'])
        self.assertFalse(run.call_args.kwargs['check'])

    def test_dispatch_surfaces_ingress_refusal_reason(self):
        command = ('python3 /home/khalid/work/baloot-autopilot3/sup/sync_dispatch.py '
                   'owner-worker-submit')
        with patch.object(sync_dispatch.sys, 'stdin') as stdin:
            stdin.buffer.read.return_value = b'{}'
            with patch.object(sync_dispatch.subprocess, 'run', return_value=type(
                    'Result', (), {'stdout': b'', 'stderr': b'owner ingress refused: bad envelope',
                                   'returncode': 1})()):
                with self.assertRaisesRegex(ValueError, 'bad envelope'):
                    sync_dispatch.dispatch(command)

    def test_subprocess_dispatch_reaches_ingress_pending(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            (state / 'owner-telegram-state.json').write_text(json.dumps({
                'questions': {'one': {'id': 'one', 'key': 'K', 'question': 'Approve?',
                                      'status': 'sent'}}}))
            script = "\n".join((
                'import sys',
                'sys.path.insert(0, %r)' % str(SUP),
                'import sync_dispatch',
                "sync_dispatch.dispatch('python3 /home/khalid/work/baloot-autopilot3/"
                "sup/sync_dispatch.py owner-pending-fetch')",
            ))
            env = dict(os.environ, OWNER_APPROVAL_STATE=str(state))
            result = subprocess.run([sys.executable, '-B', '-c', script], input=b'',
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    env=env, check=False, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        self.assertEqual(json.loads(result.stdout), [
            {'question_id': 'one', 'key': 'K', 'question': 'Approve?'}])

    def test_worker_submit_dispatches_real_ingress_with_bounded_stdin(self):
        command = ('python3 /home/khalid/work/baloot-autopilot3/sup/sync_dispatch.py '
                   'owner-worker-submit')
        payload = b'x' * (20 * 1024 * 1024 + 1)
        with patch.object(sync_dispatch.sys, 'stdin', io.TextIOWrapper(io.BytesIO(payload))):
            with self.assertRaisesRegex(ValueError, 'worker envelope exceeds byte limit'):
                sync_dispatch.dispatch(command)

    def test_worker_submit_uses_fixed_interpreter_and_fallback_refusal(self):
        command = ('python3 /home/khalid/work/baloot-autopilot3/sup/sync_dispatch.py '
                   'owner-worker-submit')
        with patch.object(sync_dispatch.sys, 'stdin') as stdin:
            stdin.buffer.read.return_value = b'{}'
            with patch.object(sync_dispatch.subprocess, 'run', return_value=type(
                    'Result', (), {'stdout': b'', 'stderr': b'', 'returncode': 1})()) as run:
                with self.assertRaisesRegex(ValueError, 'owner ingress failed with status 1'):
                    sync_dispatch.dispatch(command)
        argv = run.call_args.args[0]
        self.assertEqual(argv[:2], [sys.executable, '-B'])
        self.assertEqual(argv[-1], 'owner-worker-submit')
        self.assertFalse(run.call_args.kwargs['shell'])

    def test_ingress_cli_reports_malformed_json_with_nonzero_exit(self):
        result = subprocess.run(
            [sys.executable, '-B', str(SUP / 'owner_worker' / 'ingress.py'),
             'owner-worker-submit'],
            input=b'{', stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            check=False, timeout=60)
        self.assertEqual(result.returncode, 1)
        self.assertIn(b'owner ingress refused: worker envelope malformed JSON', result.stderr)


if __name__ == '__main__':
    unittest.main()
