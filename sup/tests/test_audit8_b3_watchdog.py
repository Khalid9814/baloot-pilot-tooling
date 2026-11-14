"""Focused watchdog behavior for batch 3. No live API, process or state writes."""
import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import time
import unittest
from sup.tests.test_audit8_b3_p1 import WatchdogFixture


def stamp(minutes=0):
    return (dt.datetime.now(dt.timezone.utc)-dt.timedelta(minutes=minutes)).strftime('%Y-%m-%dT%H:%M:%SZ')


class Watchdog(WatchdogFixture):
    def setUp(self):
        super().setUp()
        self.failure_match = None
        self.active_minutes = None
        self.edit_hook = None
        self.views = []

    def command(self, cmd, **kw):
        if isinstance(cmd, str):
            if self.failure_match and self.failure_match in cmd:
                self.commands.append((cmd, kw))
                return subprocess.CompletedProcess(cmd, 1, '', 'transport unavailable')
            if 'gh pr view' in cmd:
                if '--json state' in cmd:
                    return subprocess.CompletedProcess(cmd, 0, 'OPEN', '')
                if self.edit_hook:
                    self.edit_hook()
                return subprocess.CompletedProcess(cmd, 0, json.dumps({'labels': [dict(name='autopilot:preparing')]}), '')
            if 'systemctl --user show' in cmd and self.active_minutes and '@1.service' in cmd:
                up = float(Path('/proc/uptime').read_text().split()[0])
                return subprocess.CompletedProcess(cmd, 0, 'active '+str(int((up-self.active_minutes*60)*1e6)), '')
            if 'find ' in cmd and '-printf' in cmd:
                return subprocess.CompletedProcess(cmd, 0, str(time.time()-50*60), '')
        return super().command(cmd, **kw)

    def logs(self, rows, remote=False):
        p = self.state / 'sknana-log.txt' if remote else self.root / 'baloot-log.txt'
        p.write_text(''.join(f'{stamp(age)} {msg}\n' for age, msg in rows))

    def test_f229_failed_api_is_alerted_and_all_commands_have_deadlines(self):
        self.failure_match = 'gh pr list'
        scope = self.run_watchdog()
        self.assertTrue(any('unavailable' in msg for _, msg in scope['alerts'].values()))
        self.assertTrue(all(0 < kw.get('timeout', 0) <= 30 for _, kw in self.commands))
        self.assertTrue((self.state / 'ALERTS.open').is_file())

    def test_f229_timeout_keeps_local_escalations_observable(self):
        original = self.command
        def command(cmd, **kw):
            if isinstance(cmd, str) and 'gh pr list' in cmd:
                raise subprocess.TimeoutExpired(cmd, kw.get('timeout', 10))
            return original(cmd, **kw)
        self.command = command
        p = self.state / 'ESCALATE-9'; p.touch(); os.utime(p, (time.time()-1200,)*2)
        self.assertIn('escalation-observation-9', self.run_watchdog()['alerts'])

    def test_f230_current_gate_queue_is_capacity_not_stall(self):
        run = self.root / 'baloot-runs/prep1.abc'; run.mkdir(parents=True)
        self.active_minutes = 160
        self.logs([(159, f'[prep1] fixing PR #7 in {run}'),
                   (150, '[prep1] local gate queued: heavy-check slot busy (1 at a time)')])
        alerts = self.run_watchdog()['alerts']
        self.assertNotIn('slow-1', alerts)
        self.assertNotIn('stalled-1', alerts)

    def test_f232_infra_does_not_subtract_genuine_local_or_remote_starts(self):
        self.logs([(20+i, '[prep12] fixing PR #7') for i in range(4)])
        self.logs([(10+i, '[prep10] PR #7: last result was infrastructure-only') for i in range(4)], remote=True)
        self.assertIn('4 fix rounds in 24h', self.run_watchdog()['alerts']['cycling-7'][1])

    def test_f231_remote_rounds_are_counted(self):
        self.logs([(20+i, '[prep10] fixing PR #7') for i in range(4)], remote=True)
        self.assertIn('4 fix rounds in 24h', self.run_watchdog()['alerts']['cycling-7'][1])

    def test_f232_split_checkpoint_alerts_without_log_starts(self):
        (self.state / 'ESCALATE-7').write_text('7 split-checkpoint\n')
        self.assertEqual(self.run_watchdog()['alerts']['cycling-7'][0], 'CRIT')

    def test_f233_no_history_starts_and_persists_observation_clock(self):
        self.prs = [dict(number=7, headRefOid='a'*40, labels=[dict(name=x) for x in ('autopilot','autopilot:needs-fix')])]
        self.run_watchdog()
        path = self.state / 'watchdog/progress.json'
        record = json.loads(path.read_text())
        record['observed_since'] = stamp(300)
        record['prs']['7']['progress'] = stamp(300)
        path.write_text(json.dumps(record))
        alerts = self.run_watchdog()['alerts']
        self.assertIn('no-merges', alerts)
        self.assertIn('stalled-7', alerts)
        self.assertIn('starved-7', alerts)

    def test_f234_repeated_poll_and_stale_owner_prose_are_not_progress(self):
        self.prs = [dict(number=7, headRefOid='a'*40, labels=[dict(name=x) for x in ('autopilot','autopilot:prepared')])]
        self.logs([(200, '[prep1] fixing PR #7'), (1, 'PR #7 merge held: unchanged reason'),
                   (0, 'PR #7 waits for the owner approval')])
        self.assertIn('stalled-7', self.run_watchdog()['alerts'])

    def preparing(self):
        self.prs = [dict(number=7, labels=[dict(name='autopilot:preparing')])]
        (self.state / 'sknana-working.txt').touch()
        (self.state / 'stale-preparing-7').write_text(str(int(time.time()-1200)))

    def test_f235_failed_edit_retains_stamp_and_never_logs_healed(self):
        self.preparing(); self.failure_match = 'gh pr edit'
        self.run_watchdog()
        self.assertTrue((self.state / 'stale-preparing-7').exists())
        self.assertNotIn('HEALED', (self.root / 'baloot-log.txt').read_text())

    def test_f235_claim_arriving_during_collection_prevents_label_removal(self):
        self.preparing()
        def claim():
            (self.state / 'claimlock-7').mkdir(exist_ok=True)
        self.edit_hook = claim
        self.run_watchdog()
        self.assertFalse(any(isinstance(cmd, str) and 'gh pr edit' in cmd for cmd, _ in self.commands))

    def test_f236_unanswered_taking_is_pending_even_if_other_commands_finish(self):
        directory = self.root / 'commands'; directory.mkdir()
        p = directory / '1.taking'; p.touch(); os.utime(p, (time.time()-1800,)*2)
        (directory / '2.out').touch()
        self.assertIn('sknana-down', self.run_watchdog()['alerts'])

    def test_f237_unsuffixed_merge_escalation_is_monitored(self):
        p = self.state / 'ESCALATE'; p.touch(); os.utime(p, (time.time()-1200,)*2)
        self.assertIn('unhandled-esc-merge-slot', self.run_watchdog()['alerts'])

    def test_f261_tail_reads_only_bounded_suffix(self):
        scope = self.run_watchdog()
        path = self.root / 'big.log'; path.write_bytes(b'x'*100000 + b'\nold\nnew\n')
        import io
        from unittest.mock import patch
        calls = []
        class BoundedFile(io.BytesIO):
            def read(self, size=-1):
                calls.append(size)
                self.assert_size(size)
                return super().read(size)
            def assert_size(self, size):
                if not 0 < size <= 128: raise AssertionError('unbounded history read')
        raw = path.read_bytes()
        with patch('builtins.open', return_value=BoundedFile(raw)):
            self.assertEqual(scope['tail_lines'](str(path), 2, max_bytes=128), ['old\n', 'new\n'])
        self.assertLessEqual(sum(calls), 128)

    def test_f234_current_unexpired_head_bound_request_is_a_legitimate_wait(self):
        from unittest.mock import patch
        from sup.tests.owner_delivery_fixture import completion
        self.prs = [dict(number=7, headRefOid='a'*40, labels=[dict(name=x) for x in ('autopilot','autopilot:prepared')])]
        self.logs([(200, '[prep1] fixing PR #7')])
        (self.state/'owner-request.json').write_text(json.dumps(dict(active=dict(kind='GITHUB-APPROVAL', pr=7,
            head='a'*40, diff='c'*64, requested=time.time()-600,
            delivery=dict(outbox=str(self.state/'outbox'),block='question',key='key',wake=['wake'],marker=None,
                          attempts=1,next_retry=0,woken=True,completion=completion('key','question'))),
            retired=[], ruleset_next=None)))
        current = dict(number=7, head='a'*40, diff='c'*64, github=True, owner_merge=False,
                       up_to_date=True, green=True, review_pass=True, state='OPEN', approved=False)
        with patch('merge_slot.collect', return_value=[current]):
            self.assertNotIn('stalled-7', self.run_watchdog()['alerts'])
        current['head'] = 'b'*40
        with patch('merge_slot.collect', return_value=[current]):
            self.assertIn('stalled-7', self.run_watchdog()['alerts'])

    def test_f235_successful_heal_holds_claim_mutex_and_clears_stamp(self):
        import fcntl
        self.preparing()
        original = self.command
        def command(cmd, **kw):
            if isinstance(cmd, str) and 'gh pr edit' in cmd:
                with (self.state/'.claimlock.mutex').open('a') as other:
                    with self.assertRaises(BlockingIOError): fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return original(cmd, **kw)
        self.command = command
        self.run_watchdog()
        self.assertFalse((self.state/'stale-preparing-7').exists())
        self.assertIn('HEALED', (self.root/'baloot-log.txt').read_text())

    def test_f190_durable_chooser_action_enters_supervisor_critical_outbox(self):
        (self.state/'plan-next-action.json').write_text(json.dumps(dict(identity='a'*64, reason='S: WRITE exact missing packet')))
        scope = self.run_watchdog()
        self.assertIn('plan-next-action-'+ 'a'*12, scope['alerts'])
        self.assertIn('CRITICAL: S: WRITE exact missing packet', (self.state/'watchdog/outbox.txt').read_text())


if __name__ == '__main__': unittest.main()
