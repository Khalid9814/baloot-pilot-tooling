"""Main CI identity and the independent priority-only freeze predicate."""
import importlib.util; from sup.checks.baloot_source import read_baloot
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
H = 'a' * 40


class MainHealth(unittest.TestCase):
    def module(self):
        spec = importlib.util.spec_from_file_location('main_health_test', SUP / 'main_health.py')
        m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
        return m

    def observe(self, checks=None, runs=None, fail=None):
        checks = checks if checks is not None else [self.check(1, 11, 'success')]
        runs = runs if runs is not None else [dict(id=101, check_suite_id=11, event='push')]
        def run(argv):
            endpoint = next(x for x in argv if x.startswith('repos/'))
            if fail and fail in endpoint: raise ValueError('API unavailable')
            if endpoint.endswith('commits/main'): return json.dumps(dict(sha=H))
            if '/check-runs?' in endpoint: return json.dumps([dict(check_runs=checks)])
            if '/actions/runs?' in endpoint: return json.dumps([dict(workflow_runs=runs)])
            raise AssertionError(argv)
        m = self.module()
        with patch.object(m, 'run', side_effect=run): return m.observe()

    @staticmethod
    def check(n, suite, conclusion):
        return dict(id=n, name='tests', status='completed', conclusion=conclusion,
                    app=dict(slug='github-actions'), check_suite=dict(id=suite))

    def test_a1_16_failed_or_empty_observation_is_unknown(self):
        for failure in ('commits/main', '/check-runs?', '/actions/runs?'):
            with self.subTest(failure=failure): self.assertEqual(self.observe(fail=failure)['state'], 'unknown')
        self.assertEqual(self.observe(checks=[])['state'], 'unknown')
        self.assertEqual(self.observe()['state'], 'green')

    def test_a1_17_schedule_name_never_masks_push_failure(self):
        checks = [self.check(1, 11, 'failure'), self.check(2, 12, 'failure')]
        runs = [dict(id=101, check_suite_id=11, event='schedule'), dict(id=102, check_suite_id=12, event='push')]
        result = self.observe(checks, runs)
        self.assertEqual(result['state'], 'red')
        self.assertEqual(result['red'], ['tests [check 2]'])
        self.assertEqual(result['scheduled'], ['tests [check 1]'])
        self.assertEqual(self.observe(checks[:1], runs)['state'], 'green')
        self.assertEqual(self.observe(checks[1:], runs[:1])['state'], 'unknown')

    def test_scheduled_in_progress_check_never_freezes_merges(self):
        pending = self.check(1, 11, None); pending['status'] = 'in_progress'
        runs = [dict(id=101, check_suite_id=11, event='schedule')]
        self.assertEqual(self.observe([pending], runs)['state'], 'green')

    def test_a1_18_order_cannot_widen_red_or_unknown_authorization(self):
        m = self.module()
        for health in ('red', 'unknown'):
            for label in ('autopilot:prepared', 'owner-approved'):
                self.assertFalse(m.permitted(dict(state=health), {label}))
            self.assertTrue(m.permitted(dict(state=health), {'autopilot:priority'}))
        self.assertTrue(m.permitted(dict(state='green'), set()))

    def test_a1_18_live_selection_keeps_freeze_separate_from_owner_order(self):
        text = read_baloot(SUP.parent / 'baloot.sh')
        start = text.index('_owner_next='); end = text.index('  # Main moved', start)
        import subprocess, tempfile
        with tempfile.TemporaryDirectory() as d:
            Path(d, 'owner-merge-priority').write_text('9\n')
            block = text[start:end]
            from sup.tests.test_audit8_b6_slot import function
            helpers = function('slot_blocker')+function('slot_clear_blocker')
            script = '''S="$1"; _ordered="9 1"; prio=1; _main_health=red
python3() { [ "${*: -1}" = 1 ]; }
gh() { case "$*" in *headRefOid*) echo aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa;; *) echo true;; esac; }
''' + helpers + block + '\necho admitted-$cand; break; done\n'
            out = subprocess.run(['bash', '-c', script, '_', d], capture_output=True, text=True)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertEqual(out.stdout.strip(), 'admitted-1')
