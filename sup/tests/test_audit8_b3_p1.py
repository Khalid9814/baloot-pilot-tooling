"""Batch 3 P1 regressions; all observations and writes use disposable state."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'sup'))
spec = importlib.util.spec_from_file_location('audit8_b3_plan', ROOT / 'sup/plan-next.py')
PN = importlib.util.module_from_spec(spec)
spec.loader.exec_module(PN)


class WatchdogFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.state = self.root / 'baloot-state'
        (self.state / 'watchdog').mkdir(parents=True)
        (self.root / 'sup').mkdir()
        (self.root / 'sup/health_invariants.py').write_text('def check(now): return {}\n')
        (self.root / 'baloot-log.txt').touch()
        self.commands = []
        self.prs = []

    def command(self, cmd, **kw):
        self.commands.append((cmd, kw))
        out = json.dumps(self.prs) if isinstance(cmd, str) and 'gh pr list' in cmd else ''
        if isinstance(cmd, list) and 'auth' in cmd:
            out = '{"loggedIn": true}'
        return subprocess.CompletedProcess(cmd, 0, out, '')

    def run_watchdog(self):
        source = (ROOT / 'watchdog.py').read_text().replace(
            '/home/khalid/work/baloot-autopilot3', str(self.root)).replace(
            '/home/khalid/work/codex-tasks/sknana-cmd', str(self.root / 'commands'))
        read_text = Path.read_text
        def fixture_read(path, *args, **kwargs):
            # Both systemctl and its consumer see a host older than the fixture run.
            if path == Path('/proc/uptime'):
                return '604800.0 0.0\n'
            return read_text(path, *args, **kwargs)
        with patch('subprocess.run', side_effect=self.command), \
                patch.object(Path, 'read_text', fixture_read):
            scope = {'__name__': 'audit8_watchdog'}
            exec(compile(source, str(ROOT / 'watchdog.py'), 'exec'), scope)
        return scope


class CorruptWatchdog(WatchdogFixture):
    def test_f228_corrupt_records_still_publish_independent_escalations(self):
        (self.state / 'load-level').write_text('LEVEL=red\nSINCE=garbage\n')
        (self.state / 'current').write_text('   \n')
        (self.state / 'watchdog/state.json').write_text('[]')
        (self.state / 'ESCALATE-42').touch()
        import os, time
        os.utime(self.state / 'ESCALATE-42', (time.time()-1200,)*2)
        scope = self.run_watchdog()
        self.assertIn('unhandled-esc-42', scope['alerts'])
        self.assertTrue(any('state' in k or 'detector' in k for k in scope['alerts']))
        self.assertIn('unhandled-esc-42', (self.state / 'ALERTS.open').read_text())

    def test_f228_invalid_saved_timestamp_and_stale_stamp_are_alerts(self):
        (self.state / 'watchdog/state.json').write_text(json.dumps(
            {'unhandled-esc-42': {'sev': 'CRIT', 'sent': 'yesterday'}}))
        (self.state / 'sknana-working.txt').touch()
        (self.state / 'stale-preparing-7').write_text('yesterday')
        self.prs = [dict(number=7, labels=[dict(name='autopilot:preparing')])]
        self.run_watchdog()
        self.assertTrue((self.state / 'ALERTS.open').is_file())
        self.assertIn('state', (self.state / 'ALERTS.open').read_text())
        # G057: early publication must keep corruption visible until the final
        # publication; a later invocation with repaired state clears it.
        self.assertIn('watchdog-state', (self.state / 'ALERTS.open').read_text())
        self.run_watchdog()
        self.assertNotIn('watchdog-state', (self.state / 'ALERTS.open').read_text())


class OwnerAndAdoption(unittest.TestCase):
    def test_f161_github_comment_is_context_never_owner_intent(self):
        with patch('plan_owner.Owner.block', return_value='verified owner chat') as block:
            with self.assertRaises((ValueError, PN.Fatal)):
                PN.packet_owner_source({}, 'https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-123')
            # Owner.block is the shared chain verifier; do not duplicate it.
            self.assertEqual(PN.packet_owner_source({}, 'ledger:2026-11-11T20:54:52Z'), 'verified owner chat')
            self.assertEqual(block.call_count, 1)

    def test_f173_adoption_marker_is_checked_even_under_owner_override(self):
        with tempfile.TemporaryDirectory() as d, patch.object(PN, 'TASKS', Path(d)), \
             patch.object(PN, 'owner_start_override', return_value=True):
            plan = {'execution_policy': {'roadmap_adoption': 'required'}, 'roadmap_sha256': 'a'*64}
            (Path(d) / 'ADOPTION-IN-PROGRESS').touch()
            self.assertTrue(PN.executable_problems(plan, 'unused'))

    def test_f173_paired_roadmap_hash_must_match_even_under_override(self):
        import hashlib
        with tempfile.TemporaryDirectory() as d, patch.object(PN, 'TASKS', Path(d)), \
             patch.object(PN, 'PILOT', Path(d)/'pilot'), \
             patch.object(PN, 'owner_start_override', return_value=True):
            # db89728 reports the already-verified override by plan/decision
            # identity. Supply that contract and keep its real writes private.
            state=Path(d)/'pilot/baloot-state';state.mkdir(parents=True)
            (state/'plan-start-override').write_text('2026-11-11T20:54:52Z\n')
            path = Path(d) / 'roadmap-current.json'
            path.write_bytes(b'approved roadmap')
            plan = {'execution_policy': {'roadmap_adoption': 'required'},
                    '_source_sha256': 'a'*64,
                    'roadmap_sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
            self.assertEqual(PN.executable_problems(plan, 'unused'), [])
            self.assertEqual(json.loads((state/'plan-start-override-status.json').read_text())['plan_sha256'],plan['_source_sha256'])
            path.write_bytes(b'old roadmap')
            self.assertTrue(PN.executable_problems(plan, 'unused'))


if __name__ == '__main__': unittest.main()
