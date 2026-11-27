"""Allow only the two bounded owner ingress operations through sync dispatch."""
import io
import sys
import unittest
from unittest.mock import patch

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
                        'Result', (), {'stdout': b'ok'})()) as run:
                    self.assertEqual(sync_dispatch.dispatch(command), 0)
        self.assertEqual(output.getvalue(), b'ok')
        self.assertFalse(run.call_args.kwargs['shell'])
        self.assertTrue(run.call_args.kwargs['check'])


if __name__ == '__main__':
    unittest.main()
