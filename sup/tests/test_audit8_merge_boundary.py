"""Fresh final merge authorization; all external observations are fixtures."""
import json; from sup.checks.baloot_source import read_baloot
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
import merge_enforcement as enforcement
import merge_slot

HEAD = 'a' * 40


class FinalAuthorization(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)
        (self.state / 'MERGE_APPROVED').touch()
        self.row = dict(state='open', head=dict(sha=HEAD), labels=[])
        from sup.tests.ci_fixture import install
        self.checks = install(self.state, HEAD, context='quality')

    def check(self, pause='[]', threads=True):
        def run(argv):
            # G005: current guard refreshes contexts, CI and reviews too.
            if 'rules/branches/main' in argv[-1]:return '["quality"]'
            if argv[0]=='bash':return self.checks
            return json.dumps(self.row) if 'pulls/7' in argv[-1] else pause
        with patch('merge_slot.run', side_effect=run), patch('merge_slot.threads_resolved', return_value=threads), \
             patch('main_health.observe', return_value=dict(state='green')), \
             patch('merge_slot.pages', return_value=[]), patch('merge_slot.review_pass', return_value=True), \
             patch('merge_producer.bot_verdict', return_value='clean'):
            merge_slot.final_authorization(self.state, 7, HEAD)

    def test_a1_3_fresh_stop_pause_and_revoked_merge_consent(self):
        self.check()
        (self.state / 'STOP').touch()
        with self.assertRaises(ValueError): self.check()
        (self.state / 'STOP').unlink()
        with self.assertRaises(ValueError): self.check(pause='[{}]')
        with self.assertRaises(ValueError): self.check(pause='{}')
        (self.state / 'MERGE_APPROVED').unlink()
        with self.assertRaises(ValueError): self.check()

    def test_a1_3_a1_4_every_blocking_label_and_unreadable_state(self):
        for label in ('hold', 'needs-fix', 'preparing', 'escalated'):
            with self.subTest(label=label):
                self.row['labels'] = [dict(name='autopilot:' + label)]
                with self.assertRaises(ValueError): self.check()
        self.row.pop('labels')
        with self.assertRaises((ValueError, KeyError)): self.check()

    def test_a1_31_new_threads_closed_pr_and_replaced_head_refuse(self):
        with self.assertRaises(ValueError): self.check(threads=False)
        self.row['state'] = 'closed'
        with self.assertRaises(ValueError): self.check()

    def test_a1_3_hold_arriving_during_final_network_work_is_observed_last(self):
        def run(argv):
            return json.dumps(self.row) if 'pulls/7' in argv[-1] else '[]'
        def threads(_):
            self.row['labels'] = [dict(name='autopilot:hold')]
            return True
        with patch('merge_slot.run', side_effect=run), \
             patch('merge_slot.threads_resolved', side_effect=threads), \
             patch('main_health.observe', return_value=dict(state='green')):
            with self.assertRaises(ValueError):
                merge_slot.final_authorization(self.state, 7, HEAD)
        self.row['state'] = 'open'; self.row['head']['sha'] = 'b' * 40
        with self.assertRaises(ValueError): self.check()

    def test_a1_4_escalated_never_enters_scheduler(self):
        p = dict(number=7, title='fix', headRefOid=HEAD, headRefName='topic',
                 labels=[dict(name='autopilot:prepared'), dict(name='autopilot:escalated')], files=[dict(path='a.txt')])
        row = merge_slot.collect_row('fixture', self.state, p, ['quality'])
        self.assertEqual(merge_slot.ordered([row]), [])

    def test_a1_3_a1_31_live_put_executes_final_guard_and_refuses(self):
        text = read_baloot(SUP.parent / 'baloot.sh')
        # G005: the final guard owns the fresh completion check.
        # audit11 b3-ledger G056: one final targeted guard owns freshness and yield.
        start = text.index('  _judged_base=')
        stop = text.index('    _merged_sha=', start)
        block = text[start:stop] + '\n    :\nfi\n'
        script = '''D="$1"; W="$1"; S="$1"; R=fixture; pr=7; GATE_SHA=''' + HEAD + '''
merge_slot_yield() { :; }
git() { echo bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb; }
log() { :; }
python3() { echo "$*" >> "$D/guards"; return 1; }
gh() { echo PUT > "$D/put"; }
''' + block
        result = subprocess.run(['bash', '-c', script, '_', str(self.state)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.state / 'put').exists(), 'PUT ran after fresh authorization refused')
        self.assertIn('--head ' + HEAD, (self.state / 'guards').read_text())


class FreezePolicy(unittest.TestCase):
    def test_a1_5_third_failed_reaudit_refuses_remediation(self):
        plan = dict(slices=[])
        with self.assertRaisesRegex(ValueError, 'round 3 non-clean'):
            enforcement.policy_gate(plan, 'fixture', 7, 'LR130-REMEDIATE-3',
                                    {'LR130-REAUDIT-3'}, lambda _: False, round3_failed=True)
        enforcement.policy_gate(plan, 'fixture', 7, 'OWN-LR130-LOOP-ESCALATION',
                                {'LR130-REAUDIT-3'}, lambda _: False, round3_failed=True)
