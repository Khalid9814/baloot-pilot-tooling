"""Disposable watchdog delivery, restart and observation regressions."""
import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from sup.tests.test_audit8_b3_watchdog import Watchdog as Fixture
ROOT = Path(__file__).resolve().parents[2]


class Detector(Fixture):
    # Inherit the production-shaped command adapter, not the prior test cases.
    def test_g059_rerun_preserves_unclaimed_outbox(self):
        out = self.state/'watchdog/outbox.txt'
        out.write_text('CRITICAL: prior notification\n')
        self.run_watchdog()
        self.assertIn('prior notification', out.read_text())

    def test_g160_sync_failure_survives_unrelated_traffic_and_missing_source(self):
        import sys
        sys.path.insert(0, str(ROOT/'sup'))
        import sync_result
        failed=dict(version=1,attempt='failed-1',status='failed',reason='wrong bytes')
        sync_result._append_history(self.state,failed,None,None)
        result=dict(failed,observed=time.time(),code_generation='a'*64,history=failed['history'])
        receipt=self.state/'sync-result.json';receipt.write_text(json.dumps(result))
        commands = self.root/'commands'; commands.mkdir()
        sync=commands/'old.out';sync.write_text('ap3-sync done\nSYNC-MISMATCH: wrong bytes\n')
        os.utime(sync, (time.time()-300,)*2)
        for n in range(35): (commands/f'{n}.out').write_text('unrelated\n')
        self.assertIn('sync-mismatch', self.run_watchdog()['alerts'])
        sync.unlink()
        self.assertIn('sync-mismatch', self.run_watchdog()['alerts'])
        (commands/'success.out').write_text('ap3-sync done\nSYNC-VERIFY OK\n')
        self.assertIn('sync-mismatch', self.run_watchdog()['alerts'])
        success=dict(version=1,attempt='success-2',status='ok',reason='')
        sync_result._append_history(self.state,success,None,None)
        result=dict(success,observed=time.time(),code_generation='a'*64,state_revision='b'*64,pr_revisions={},history=success['history'])
        receipt.write_text(json.dumps(result))
        self.assertNotIn('sync-mismatch', self.run_watchdog()['alerts'])

    def test_g161_adoption_uses_current_invocation(self):
        self.active_minutes = 160
        old = self.root/'baloot-runs/prep1.old'; old.mkdir(parents=True)
        new = self.root/'baloot-runs/prep1.new'; new.mkdir()
        self.logs([(200, f'[prep1] fixing PR #1 in {old}'),
                   (155, f'[prep1] preparing open PR #2 in {new}')])
        alerts = self.run_watchdog()['alerts']
        self.assertIn('preparing open PR #2', alerts['slow-1'][1])
        self.logs([(200, f'[prep1] fixing PR #1 in {old}')])
        self.assertNotIn('fixing PR #1', self.run_watchdog()['alerts']['slow-1'][1])

    def test_g057_local_alert_is_durable_before_slow_observer(self):
        p = self.state/'ESCALATE-9'; p.touch(); os.utime(p, (time.time()-1200,)*2)
        original = self.command
        def command(cmd, **kw):
            if isinstance(cmd, str) and 'systemctl --user list-units' in cmd:
                self.assertIn('ESCALATE-9', (self.state/'watchdog/outbox.txt').read_text())
            return original(cmd, **kw)
        self.command = command
        self.run_watchdog()

    def test_g057_nested_observer_preserves_independent_deadlines(self):
        import signal
        from unittest.mock import patch
        original=self.command;clock=[0.0];handlers={};timers=[];fired=[];after_deadline=[]
        def command(cmd, **kw):
            if fired:after_deadline.append(cmd)
            if isinstance(cmd,str) and 'systemctl --user list-units' in cmd:
                self.assertGreater(timers[-1], 0, 'deadline must be armed before the observer')
                clock[0]=41.0
                fired.append(True)
                handlers[signal.SIGALRM](signal.SIGALRM,None)
            return original(cmd,**kw)
        self.command=command
        with patch('time.monotonic',side_effect=lambda:clock[0]), \
             patch('signal.signal',side_effect=lambda number,handler:handlers.update({number:handler})), \
             patch('signal.setitimer',side_effect=lambda kind,delay:timers.append(delay)):
            result=self.run_watchdog()
        self.assertEqual(fired,[True])
        self.assertTrue(after_deadline, 'slow observation starved independent later detectors')
        self.assertTrue(any('gh' in str(cmd) for cmd in after_deadline),'later GitHub detector never received its own budget')
        self.assertTrue(any(0<delay<=40 for delay in timers),'shared deadline was never armed')
        self.assertIn('DetectorDeadline', result['alerts']['watchdog-detector-2'][1])
        self.assertIn('deadline', result['alerts']['watchdog-detector-2'][1])
        self.assertEqual(timers[-1], 0, 'deadline timer must be disarmed after detection')

    def test_g059_spool_commits_before_cooldown_replacement(self):
        from unittest.mock import patch
        original=os.replace;out=self.state/'watchdog/outbox.txt'
        incident=self.state/'ESCALATE-9';incident.touch();os.utime(incident,(time.time()-1200,)*2)
        def replace(source,dest):
            if str(dest).endswith('/watchdog/state.json') and out.exists() and 'CRITICAL:' in out.read_text():
                raise OSError('simulated crash after real alert publication, before cooldown')
            return original(source,dest)
        with patch('os.replace',side_effect=replace),self.assertRaises(OSError):self.run_watchdog()
        self.assertIn('CRITICAL:',(self.state/'watchdog/outbox.txt').read_text())


class Shell(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)/'pilot'; self.w = self.root/'baloot-state/watchdog'
        self.w.mkdir(parents=True); (self.root/'sup').mkdir(); (self.root/'bin').mkdir()
        self.script = self.root/'watchdog.sh'
        self.script.write_text((ROOT/'watchdog.sh').read_text().replace('/home/khalid/work/baloot-autopilot3', str(self.root)))
        from sup.tests.health_fixture import install_health
        install_health(self.root)
        from sup.tests.notification_fixture import install_helpers
        install_helpers(self.root)
        from sup.tests.notification_fixture import configure_channels
        refusal=self.root/'notify-refusal';refusal.touch()
        configure_channels(self.root,self.root/'notification-calls',refusal)
        stub = self.root/'bin/systemd-run'; stub.write_text('#!/bin/bash\nexit 0\n'); stub.chmod(0o755)
        self.env = dict(os.environ, BALOOT_NOTIFY='1', PATH=str(self.root/'bin')+':'+os.environ['PATH'])

    def tick(self, *args):
        return subprocess.run(['bash', str(self.script), *args], env=self.env, capture_output=True, text=True, timeout=10)

    def test_g059_handoff_precedes_next_producer(self):
        (self.w/'outbox.txt').write_text('CRITICAL: retained before crash\n')
        (self.root/'watchdog.py').write_text('from pathlib import Path\nPath('+repr(str(self.w/'outbox.txt'))+').write_text("")\n')
        self.assertEqual(self.tick().returncode, 0)
        self.assertIn('retained before crash', (self.w/'pending.txt').read_text())

    def test_g057_detector_failure_enters_durable_retry(self):
        (self.root/'watchdog.py').write_text('raise SystemExit(124)\n')
        self.assertEqual(self.tick().returncode, 0)
        self.assertIn('detector', (self.w/'pending.txt').read_text())

    def test_g165_selftest_failure_is_durable_and_has_completed_stamp(self):
        (self.root/'sup/selftest.sh').write_text('echo FAIL fixture\nexit 1\n')
        self.tick('--selftest')
        self.assertTrue((self.root/'baloot-state/selftest.completed').exists())
        self.assertTrue(list((self.w/'spool').glob('*.txt')))
        self.assertFalse((self.root/'baloot-state/selftest.running').exists())

    def test_g165_abandoned_selftest_is_reported(self):
        (self.root/'baloot-state/selftest.running').write_text('interrupted invocation\n')
        (self.root/'sup/selftest.sh').write_text('exit 0\n')
        self.tick('--selftest')
        self.assertTrue(any('abandoned' in p.read_text() for p in (self.w/'spool').glob('*.txt')))
