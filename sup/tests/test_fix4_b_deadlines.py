"""Hang guards and durable escalation; all external calls/state are disposable."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from sup import health_invariants as health
from sup.tests.test_audit8_b3_p1 import WatchdogFixture
from sup.tests.test_polish2_b5_watchdog import Shell as ShellFixture

ROOT = Path(__file__).resolve().parents[2]


class WatchdogDeadlines(WatchdogFixture):
    def setUp(self):
        super().setUp()
        (self.root/'commands').mkdir()
        (self.root/'autoreview').mkdir()
        (self.root/'autoreview/autoreview.log').touch()

    def test_auth_timeout_escalates_across_ticks_and_success_resets_only_its_streak(self):
        original = self.command
        def timeout(cmd, **kw):
            if isinstance(cmd, list) and 'auth' in cmd:
                raise subprocess.TimeoutExpired(cmd, kw['timeout'])
            return original(cmd, **kw)
        self.command = timeout
        path = self.state/'watchdog/deadlines.json'
        path.write_text(json.dumps({'watchdog-detector-99':2}))
        for count, severity in ((1,'WARN'), (2,'WARN'), (3,'CRIT'), (3,'CRIT')):
            scope = self.run_watchdog()
            sev, msg = scope['alerts']['watchdog-detector-3']
            self.assertEqual(sev, severity)
            self.assertIn('duration=', msg)
            self.assertIn('guard=35s', msg)
            self.assertIn(f'consecutive={count}/3', msg)
            self.assertNotIn('claude-auth', scope['alerts'])
            self.assertEqual(json.loads(path.read_text())['watchdog-detector-99'], 2)
        self.command = original
        self.assertNotIn('watchdog-detector-3', self.run_watchdog()['alerts'])
        self.assertNotIn('watchdog-detector-3', json.loads(path.read_text()))
        self.command = timeout
        self.assertIn('consecutive=1/3', self.run_watchdog()['alerts']['watchdog-detector-3'][1])

    def test_legitimate_auth_longer_than_old_one_second_guard_completes(self):
        original = self.command
        def slow(cmd, **kw):
            if isinstance(cmd, list) and 'auth' in cmd:
                time.sleep(1.05)
            return original(cmd, **kw)
        self.command = slow
        scope = self.run_watchdog()
        self.assertNotIn('watchdog-detector-3', scope['alerts'])
        self.assertNotIn('claude-auth', scope['alerts'])

    def test_expired_early_detector_does_not_spend_later_guards(self):
        original = self.command
        clock = [0.0]
        timers = []
        handlers = {}
        def command(cmd, **kw):
            if isinstance(cmd, str) and 'systemctl --user list-units' in cmd:
                self.assertEqual(timers[-1], 20)
                clock[0] += 21
                handlers[signal.SIGALRM](signal.SIGALRM, None)
            return original(cmd, **kw)
        self.command = command
        with patch('time.monotonic', side_effect=lambda:clock[0]), \
             patch('signal.signal', side_effect=lambda n,h:handlers.update({n:h})), \
             patch('signal.setitimer', side_effect=lambda n,d:timers.append(d)):
            scope = self.run_watchdog()
        sev, msg = scope['alerts']['watchdog-detector-2']
        self.assertEqual(sev, 'WARN')
        self.assertIn('duration=21.000s', msg)
        self.assertEqual(sum(scope['DETECTOR_GUARDS'].values()), 379)
        armed = [value for value in timers if value]
        self.assertEqual(armed, [scope['DETECTOR_GUARDS'][n] for n in
                                (1,5,6,7,10,11,13,17,2,3,4,8,9,12,14,15,16)])
        self.assertEqual(timers[-1], 0)

    def test_bad_deadline_state_is_visible_and_repaired(self):
        path = self.state/'watchdog/deadlines.json'
        path.write_text('{')
        self.assertEqual(self.run_watchdog()['alerts']['watchdog-deadline-state'][0], 'CRIT')
        self.assertNotIn('watchdog-deadline-state', self.run_watchdog()['alerts'])


class HealthDeadlines(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.object(health, 'S', str(self.state)))
        self.stack.enter_context(patch('agreement_producer.wait_alerts', return_value={}))
        self.stack.enter_context(patch.object(health.subprocess, 'run', return_value=
                                       subprocess.CompletedProcess([],0,'','')))
        for name in ('deps_alerts','lessons_alerts','ledger_alerts','plan_alerts','results_alerts','nochange_alerts'):
            self.stack.enter_context(patch.object(health, name, return_value={}))

    def test_all_health_guards_and_partial_publication(self):
        budgets = []
        original = health.observation_deadline
        def record(seconds):
            budgets.append(seconds)
            return original(seconds)
        snapshots = []
        with patch.object(health, 'observation_deadline', side_effect=record), \
             patch.object(health, 'results_alerts', side_effect=health.ObservationDeadline('fixture')):
            result = health.check(publish=snapshots.append)
        self.assertEqual(budgets, [25,3,65,3,3,3,65])
        self.assertEqual(sum(budgets), 167)
        self.assertEqual(len(snapshots), 7)
        self.assertEqual(result['unread-results'][0], 'WARN')
        self.assertIn('duration=', result['unread-results'][1])
        self.assertIn('unread-results', snapshots[-1])

    def test_unread_timeout_streak_reset_and_real_violation_stays_critical(self):
        for sev in ('WARN','WARN','CRIT'):
            with patch.object(health, 'results_alerts', side_effect=health.ObservationDeadline('fixture')):
                self.assertEqual(health.check()['unread-results'][0], sev)
        with patch.object(health, 'results_alerts', return_value={'unread-results':('WARN','unread')}), \
             patch.object(health, 'ledger_alerts', return_value={'ledger-chain':('CRIT','confirmed corruption')}):
            self.assertEqual(health.check()['ledger-chain'][0], 'CRIT')
        with patch.object(health, 'results_alerts', side_effect=health.ObservationDeadline('fixture')):
            self.assertIn('consecutive=1/3', health.check()['unread-results-observation'][1])

    def test_host_subprocess_timeout_is_infrastructure_and_uses_twenty_seconds(self):
        def timeout(cmd, **kw):
            self.assertEqual(kw['timeout'], 20)
            raise subprocess.TimeoutExpired(cmd, kw['timeout'])
        with patch.object(health.subprocess, 'run', side_effect=timeout):
            self.assertEqual(health.check()['host-deps'][0], 'WARN')

    def test_nested_health_deadline_restores_parent_and_bypasses_exception_handlers(self):
        old_handler = signal.getsignal(signal.SIGALRM)
        old_timer = signal.setitimer(signal.ITIMER_REAL, 0)
        try:
            signal.setitimer(signal.ITIMER_REAL, 2)
            with self.assertRaises(health.ObservationDeadline):
                with health.observation_deadline(.02):
                    try:
                        time.sleep(.2)
                    except Exception:
                        self.fail('deadline swallowed by semantic error catch')
            remaining = signal.getitimer(signal.ITIMER_REAL)[0]
            self.assertGreater(remaining, 1.5)
            self.assertLess(remaining, 2)
            self.assertEqual(signal.getsignal(signal.SIGALRM), old_handler)
        finally:
            signal.setitimer(signal.ITIMER_REAL, *old_timer)
            signal.signal(signal.SIGALRM, old_handler)


class ReaderTimeouts(unittest.TestCase):
    def test_ledger_subprocess_timeout_escapes_semantic_failure_handler(self):
        def timeout(*args, **kw):
            self.assertEqual(kw['timeout'], 60)
            raise subprocess.TimeoutExpired(args[0], 60)
        with self.assertRaises(subprocess.TimeoutExpired):
            health.ledger_alerts(timeout)

    def test_nochange_subprocess_timeout_escapes_both_error_handlers(self):
        import datetime as dt
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            log = root/'log'; log.touch()
            marker = root/'nochange-owner-since'; marker.touch()
            os.utime(marker, (time.time()-100,)*2)
            with patch.object(health.subprocess, 'run', side_effect=subprocess.TimeoutExpired('gh',60)) as run:
                with self.assertRaises(subprocess.TimeoutExpired):
                    health.nochange_alerts([log],dt.datetime.now(dt.timezone.utc),state=root)
            self.assertEqual(run.call_args.kwargs['timeout'], 60)


class WrapperDeadlines(ShellFixture):
    def test_wrapper_timeouts_escalate_reset_and_preserve_pending(self):
        (self.root/'watchdog.py').write_text('raise SystemExit(124)\n')
        for count, severity in ((1,'WARNING'),(2,'WARNING'),(3,'CRITICAL')):
            self.assertEqual(self.tick().returncode, 0)
            pending = (self.w/'pending.txt').read_text()
            self.assertIn(f'{severity}: infrastructure watchdog detector deadline breach', pending)
            self.assertIn(f'consecutive={count}/3', pending)
            self.assertIn('duration=', pending)
            self.assertEqual((self.w/'wrapper-deadlines').read_text().strip(), str(count))
        (self.root/'watchdog.py').write_text('pass\n')
        self.tick()
        self.assertFalse((self.w/'wrapper-deadlines').exists())
        (self.root/'watchdog.py').write_text('raise SystemExit(124)\n')
        self.tick()
        self.assertEqual((self.w/'wrapper-deadlines').read_text().strip(), '1')

    def test_wrapper_budget_fits_service_and_timer(self):
        # Exercise the actual timeout arguments without waiting 400 seconds.
        stub = self.root/'bin/timeout'
        stub.write_text('#!/bin/bash\nprintf "%s\\n" "$*" >> "$RECEIPT"\n'
                        'shift 3\nexec "$@"\n')
        stub.chmod(0o755)
        receipt = self.root/'timeout-args'
        self.env['RECEIPT'] = str(receipt)
        (self.root/'watchdog.py').write_text('pass\n')
        self.assertEqual(self.tick().returncode, 0)
        self.assertIn('-k 5 400 python3 -B', receipt.read_text())
        self.assertEqual(400+5+2*(60+5)+7*(5+2), 584)
        unit = (ROOT/'units/baloot-watchdog.service').read_text()
        self.assertIn('TimeoutStartSec=590', unit)
        self.assertIn('OnUnitActiveSec=10min', (ROOT/'units/baloot-watchdog.timer').read_text())


if __name__ == '__main__':
    unittest.main()
