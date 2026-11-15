"""Real wake helper and watchdog delivery contract, using private destinations."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class Wake(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root/'sup').mkdir(); (self.root/'bin').mkdir()
        self.state = self.root/'baloot-state'; self.state.mkdir()
        for name in ('watchdog.sh', 'sup/wake-supervisor.sh'):
            text = (ROOT/name).read_text().replace('/home/khalid/work/baloot-autopilot3', str(self.root))
            text = text.replace('/home/khalid/.npm-global/bin', str(self.root/'bin'))
            (self.root/name).write_text(text)
        from sup.tests.notification_fixture import install_helpers
        install_helpers(self.root)
        (self.root/'baloot.sh').write_text('tg() {\n return 0\n}\n')
        self.pending = self.state/'pending.txt'
        self.pending.write_text('CRITICAL: fixture incident\n')
        self.calls = self.root/'calls'
        self.claude('exit 0')
        (self.state/'supervisor-session').write_text('fixture-session\n')

    def claude(self, action):
        path = self.root/'bin/claude'
        path.write_text('#!/bin/bash\necho dispatch >> "'+str(self.calls)+'"\n'+action+'\n')
        path.chmod(0o755)

    def deliver(self):
        return subprocess.run(['bash', str(self.root/'watchdog.sh'), '--deliver', str(self.pending)],
                              capture_output=True, text=True, timeout=10,
                              env=dict(os.environ, WAKE_TIMEOUT='1', BALOOT_NOTIFY='0'))

    def test_G043_unknown_client_failure_is_retained_then_late_receipt_recovers(self):
        self.claude('exit 7')
        self.assertNotEqual(self.deliver().returncode, 0)
        self.assertFalse(list((self.state/'wake').glob('crit-*')) and
                         any(p.is_file() and p.suffix != '.lock' for p in (self.state/'wake').glob('crit-*')))
        self.claude('exit 0')
        self.assertNotEqual(self.deliver().returncode, 0,'unconfirmed client failure must not resend')
        from sup.tests.notification_fixture import late_wake_success
        late_wake_success(self.root)
        self.assertEqual(self.deliver().returncode, 0)
        self.assertEqual(len(self.calls.read_text().splitlines()), 1)
        self.assertEqual(self.deliver().returncode, 0)
        self.assertEqual(len(self.calls.read_text().splitlines()), 1, 'confirmed delivery deduplicates')

    def test_G043_missing_session_is_not_started_but_timeout_needs_positive_reconciliation(self):
        (self.state/'supervisor-session').unlink()
        self.assertNotEqual(self.deliver().returncode, 0)
        (self.state/'supervisor-session').write_text('fixture-session\n')
        self.claude('sleep 5')
        self.assertNotEqual(self.deliver().returncode, 0)
        self.claude('exit 0')
        self.assertNotEqual(self.deliver().returncode, 0,'unconfirmed client failure must not resend')
        from sup.tests.notification_fixture import late_wake_success
        late_wake_success(self.root)
        self.assertEqual(self.deliver().returncode, 0)
        self.assertEqual(len(self.calls.read_text().splitlines()), 1)


if __name__ == '__main__': unittest.main()
