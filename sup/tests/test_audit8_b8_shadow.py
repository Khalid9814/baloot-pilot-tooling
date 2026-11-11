"""Optional shadow observers cannot rewrite a completed child's status."""
import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
import isolate
from sup.tests.test_isolation import fixture_config


class ShadowStatus(unittest.TestCase):
    def invoke(self, code, failing):
        with tempfile.TemporaryDirectory() as td, contextlib.ExitStack() as stack:
            root = Path(td); (root / 'isolation-mode').write_text('shadow')
            command = ['codex', 'exec', '-C', str(root / 'task'), '-']
            process = Mock(control_fd=None); process.wait.return_value = code; process.poll.return_value = code
            stack.enter_context(patch.object(isolate, 'STATE', root))
            stack.enter_context(patch.object(sys, 'argv', ['isolate.py', '--', *command]))
            stack.enter_context(patch.object(isolate, 'configuration', return_value=fixture_config(root)))
            stack.enter_context(patch.object(isolate, 'preflight', return_value=None))
            stack.enter_context(patch.object(isolate, 'cap_shadow', return_value=None))
            stack.enter_context(patch.object(isolate, 'access_events', return_value=([], True)))
            stack.enter_context(patch.object(isolate, 'verify_git_config', return_value=None))
            stack.enter_context(patch.object(isolate, 'rotate_shadow', return_value=None))
            guard = stack.enter_context(patch.object(isolate, 'guarded_popen', return_value=process))
            stack.enter_context(patch.object(isolate, failing, side_effect=OSError('observer storage unavailable')))
            errors = stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
            result = isolate.main()
            self.assertEqual(result, code)
            self.assertEqual(guard.call_count, 1, 'shadow must run exactly once')
            self.assertIn('INCOMPLETE', errors.getvalue())
            self.assertFalse(list(root.glob('ESCALATE-*')))

    def test_F211_completed_child_keeps_success_or_failure_after_observer_fault(self):
        for observer in ['verify_git_config', 'access_events', 'seal', 'rotate_shadow', 'write', 'close_control']:
            for code in [0, 7]:
                with self.subTest(observer=observer, code=code):
                    self.invoke(code, observer)


if __name__ == '__main__':
    unittest.main()
