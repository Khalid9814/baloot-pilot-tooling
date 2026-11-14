"""Real review bridge blocks and generated policy; no actual reviewers or GitHub."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class ReviewFlow(unittest.TestCase):
    def test_a4_3_deferred_threads_stay_visible_in_actual_job_message(self):
        text = (ROOT / 'sup/cloud_review/dispatch.sh').read_text()
        a = text.index('  jobmsg=$(printf'); b = text.index('\n  # Lesson 282', a)
        script = "n=7; h=" + 'a'*40 + "; rounds=4; _lhead=fixture; _lessons=fixture\n" + text[a:b] + '\nprintf "%s" "$jobmsg"\n'
        result = subprocess.run(['bash', '-c', script], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('MUST reply to and RESOLVE', result.stdout)
        self.assertIn('leave the thread OPEN', result.stdout)
        self.assertIn('both agents', result.stdout)

    def test_a4_4_mandatory_gates_are_exempt_from_convergence_in_permanent_policy(self):
        system = (ROOT / 'autoreview/cloud/system.md').read_text()
        self.assertIn('Mandatory gates always block', system)
        for gate in ('scope', 'size', 'freshness', 'CI consumer', 'governance'):
            self.assertIn(gate, system.split('Mandatory gates always block', 1)[1].split('\n', 1)[0])

    def test_a4_6_unlabelled_slot_head_cannot_enable_disabled_local(self):
        # G032: an unqualified local executor must never run, even for the slot.
        from sup.tests.test_polish2_b2_local import Local
        case=Local();case.setUp();self.addCleanup(case.doCleanups)
        case.state['pr']['labels']=[]
        (case.s/'current').write_text('7')
        case.assert_disabled()

    def test_a4_10_stale_changes_is_discarded_before_any_label_or_evidence_write(self):
        # G105/G106: use the full controller so current attempt and claim helpers run.
        from sup.tests.test_audit8_b2_cloud import Cloud
        case = Cloud(); case.setUp(); self.addCleanup(case.doCleanups)
        busy = case.busy()
        case.state['comments'] = [case.comment()]
        case.state['pr'].update(state='closed', head={'sha': 'b'*40})
        case.run_bridge(NODISPATCH='1')
        self.assertFalse(busy.exists())
        self.assertFalse((case.s / 'evidence-7.md').exists())
        self.assertFalse((case.s / 'guidance-7.md').exists())
        import json
        calls = [json.loads(row) for row in (case.root / 'calls').read_text().splitlines()]
        self.assertFalse(any(row[:2] == ['pr', 'edit'] for row in calls))

    def test_a4_7_rejected_evidence_is_not_accepted_by_a_bare_cached_head(self):
        # G032/G103: cached evidence cannot activate or complete disabled local.
        from sup.tests.test_polish2_b2_local import Local,HEAD
        case=Local();case.setUp();self.addCleanup(case.doCleanups)
        (case.s/'sup-reviewed').write_text('7 '+HEAD+' legacy-cache\n')
        case.assert_disabled()
        self.assertFalse((case.ar/f'done/7-{HEAD}').exists())
