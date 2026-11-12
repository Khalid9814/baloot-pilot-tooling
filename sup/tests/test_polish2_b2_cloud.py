"""Focused bridge regressions exercising the real script through offline adapters."""
import json
import ast
import datetime as dt
import os
from pathlib import Path
import time
import unittest
from sup.tests import test_audit8_b2_cloud as fixture

HEAD = fixture.HEAD
ATTEMPT = 'b2-attempt-one'
INPUT = 'd' * 64


class Cloud(unittest.TestCase):
    adapter = fixture.Cloud.adapter
    run_bridge = fixture.Cloud.run_bridge

    def setUp(self):
        fixture.SOURCE = Path(os.environ.get('B2_CLOUD', fixture.ROOT/'baloot-autoreview-cloud.sh'))
        fixture.Cloud.setUp(self)
        (self.c/'system.md').write_text('CURRENT SYSTEM POLICY\n')
        (self.root/'sup/publish-guidance.sh').write_text('''#!/bin/bash
if [ "${GUIDANCE_BAD:-0}" = 1 ]; then echo 'BLOCKED G1 fixture'; exit 1; fi
cp "$2" "$FIXTURE/baloot-state/guidance-$1.md"
''')
        (self.root/'mergegate.sh').write_text('bot_state(){ echo "${BOT_STATE:-clean}"; }\n')
        # review_input requests the full GraphQL thread record, not the count.
        gh = self.root/'bin/gh'
        gh.write_text(gh.read_text().replace("print(s['threads']);sys.exit()", "print(s['threads'] if '--jq' in a else json.dumps({'nodes': [], 'pageInfo': {'hasNextPage': False}}));sys.exit()"))

    def busy(self, age=0):
        (self.s/'review-deployments'/(ATTEMPT+'.json')).unlink(missing_ok=True)
        path = self.c/'busy/session'
        path.write_text(f'7 {HEAD} {int(time.time())-age} 0 acknowledged {ATTEMPT} {INPUT} session\n')
        return path

    def comment(self, verdict='PASS', cid=1, extra=''):
        body = (f'Claude review {verdict} at head {HEAD}\n'
                f'REVIEW-ATTEMPT: {ATTEMPT}\nREVIEW-INPUT: {INPUT}\n'
                '## Blocking findings\nsup/example.py:12 causes a concrete failure\n'
                '## Repair guidance\nRepair the concrete failure with a failing-first test.\n'
                'REVIEW-FINDINGS: [{"path":"sup/example.py","line":12,"reason":"Concrete failure"}]\n'+extra)
        return dict(id=cid, body=body, updated_at='2026-11-12T00:00:00Z')

    def test_g105_acknowledged_timeout_keeps_session_owned(self):
        self.busy(age=5000)
        self.run_bridge()
        self.assertTrue((self.c/'uncertain/session').exists())
        self.assertFalse((self.root/'dispatched').exists())

    def test_g105_old_attempt_result_is_not_collected_for_new_job(self):
        busy = self.busy()
        (self.c/'pool').write_text('session\nsession2\n')
        self.state['comments'] = [self.comment().copy()]
        self.state['comments'][0]['body'] = self.state['comments'][0]['body'].replace(ATTEMPT, 'older-attempt')
        self.run_bridge(MARK_OK='1')
        self.assertTrue(busy.exists())
        self.assertFalse((self.root/'marks').exists())

    def test_g106_superseded_pending_changes_rearms_after_input_correction(self):
        self.busy(); self.state['threads'] = 1; self.state['comments'] = [self.comment()]
        self.run_bridge(MARK_OK='1', NODISPATCH='1')
        pending = self.c/f'passpending-7-{HEAD}'
        self.assertTrue(pending.exists())
        self.state['threads'] = 0
        self.state['comments'].append(self.comment('CHANGES REQUESTED', cid=2))
        self.run_bridge(MARK_OK='0', NODISPATCH='1')
        self.assertFalse(pending.exists())
        self.state['pr']['body'] = 'corrected packet'
        self.state['pr']['labels'] = [{'name':'autopilot:prepared'}]
        self.run_bridge()
        self.assertTrue((self.root/'dispatched').exists())

    def test_g106_legacy_pending_is_archived_and_rearmed(self):
        pending = self.c/f'passpending-7-{HEAD}'
        pending.write_text('session\n')
        (self.root/f'autoreview/done/7-{HEAD}').touch()
        self.state['comments'] = [self.comment('CHANGES REQUESTED')]
        self.run_bridge()
        self.assertFalse(pending.exists())
        self.assertTrue((self.root/'dispatched').exists())

    def test_g106_pending_deadline_has_alerted_terminal_recovery(self):
        busy = self.busy(age=10000)
        pending = self.c/f'passpending-7-{HEAD}'
        busy.rename(pending)
        self.run_bridge(NODISPATCH='1')
        self.assertFalse(pending.exists())
        self.assertTrue((self.c/'uncertain/session').exists())
        self.assertTrue((self.s/'ESCALATE-reviewdeferred-7').exists())

    def test_g107_pending_pass_keeps_result_and_publishes_followups(self):
        self.busy(); self.state['threads'] = 1
        self.state['comments'] = [self.comment(extra='## FOLLOWUP explanation\nTHREAD-ID: PRRT_example\nFollow-up reason\n')]
        self.run_bridge(MARK_OK='1', NODISPATCH='1')
        pending = self.c/f'passpending-7-{HEAD}'
        self.assertTrue(pending.exists())
        self.assertIn(ATTEMPT, pending.read_text())
        self.state['threads'] = 0
        self.run_bridge(MARK_OK='1', NODISPATCH='1')
        self.assertFalse(pending.exists())
        self.assertIn('Follow-up reason', (self.s/'followup-proposals/PRRT_example.md').read_text())

    def test_g108_followup_wording_is_a_versioned_update(self):
        for cid, explanation in ((1, 'Original explanation'), (2, 'Improved explanation')):
            self.busy()
            self.state['comments'] = [self.comment('CHANGES REQUESTED', cid,
                '## FOLLOWUP explanation\nTHREAD-ID: PRRT_example\n'+explanation+'\n')]
            self.run_bridge(NODISPATCH='1')
        self.assertIn('Improved explanation', (self.s/'followup-proposals/PRRT_example.md').read_text())
        self.assertFalse((self.c/'busy/session').exists())
        versions = list((self.s/'followup-proposals/history/PRRT_example').glob('*.md'))
        self.assertTrue(any('Original explanation' in p.read_text() for p in versions))

    def test_g109_empty_changes_is_infrastructure_and_preserves_evidence(self):
        busy = self.busy(); self.state['comments'] = [self.comment('CHANGES REQUESTED')]
        self.state['comments'][0]['body'] = self.state['comments'][0]['body'].split('## Blocking findings')[0]
        self.run_bridge(NODISPATCH='1')
        self.assertTrue(busy.exists())
        self.assertFalse((self.s/'evidence-7.md').exists())
        self.assertFalse((self.root/'marks').exists())
        self.assertTrue((self.s/'ESCALATE-reviewinvalid-7').exists())

    def test_g110_rejected_guidance_never_installs_or_acknowledges(self):
        busy = self.busy(); self.state['comments'] = [self.comment('CHANGES REQUESTED')]
        self.run_bridge(GUIDANCE_BAD='1', NODISPATCH='1')
        self.assertTrue(busy.exists())
        self.assertFalse((self.s/'guidance-7.md').exists())
        self.assertFalse((self.s/'evidence-7.md').exists())
        self.assertTrue((self.s/'ESCALATE-reviewguidance-7').exists())

    def test_g110_duplicate_guidance_must_be_revalidated(self):
        busy = self.busy(); record = busy.read_text().split()
        (self.s/'guidance-7.md').write_text(f'## AUTOREVIEW head {HEAD} job {record[2]} cursor 0\ninvalid guidance\n')
        self.state['comments'] = [self.comment('CHANGES REQUESTED')]
        self.run_bridge(GUIDANCE_BAD='1', NODISPATCH='1')
        self.assertTrue(busy.exists())
        self.assertTrue((self.s/'ESCALATE-reviewguidance-7').exists())

    def test_g109_unusable_finding_location_is_not_a_repair_round(self):
        busy = self.busy(); self.state['comments'] = [self.comment('CHANGES REQUESTED')]
        self.state['comments'][0]['body'] = self.state['comments'][0]['body'].replace('"sup/example.py"', '"../outside"')
        self.run_bridge(NODISPATCH='1')
        self.assertTrue(busy.exists())
        self.assertFalse((self.s/'evidence-7.md').exists())

    def test_g111_pending_pass_obeys_current_bot_completion(self):
        self.busy(); self.state['threads'] = 1; self.state['comments'] = [self.comment()]
        self.run_bridge(MARK_OK='1', NODISPATCH='1')
        self.state['threads'] = 0
        self.run_bridge(MARK_OK='1', BOT_STATE='none', NODISPATCH='1')
        self.assertFalse((self.root/'marks').exists())
        self.assertTrue((self.c/f'passpending-7-{HEAD}').exists())

    def test_g111_remark_shortcut_obeys_bot_and_threads(self):
        self.run_bridge(MARK_OK='1', BOT_STATE='none')
        self.assertFalse((self.root/'marks').exists())

    def test_g120_dispatch_sends_current_system_and_preserves_receipt(self):
        self.run_bridge()
        msg = (self.root/'dispatched').read_text()
        self.assertIn('CURRENT SYSTEM POLICY', msg)
        self.assertIn('REVIEW-ATTEMPT:', msg)
        receipts = list((self.c/'deployments').glob('*.json'))
        self.assertEqual(len(receipts), 1)
        receipt = json.loads(receipts[0].read_text())
        self.assertEqual(receipt['session'], 'session')
        self.assertEqual(len(receipt['policy_sha256']), 64)
        (self.c/'system.md').write_text('UPDATED SYSTEM POLICY')
        # A second dispatch on another session carries the updated policy bytes.
        (self.c/'pool').write_text('session2\n')
        (self.c/'busy/session').unlink()
        self.state['pr']['body'] = 'new task input'
        self.run_bridge()
        self.assertIn('UPDATED SYSTEM POLICY', (self.root/'dispatched').read_text())

    def dispatch_alerts(self):
        source = (fixture.ROOT/'watchdog.py').read_text().replace(
            '/home/khalid/work/baloot-autopilot3', str(self.root))
        tree = ast.parse(source)
        start = source[:source.index('# Detector 7: review dispatch.')].count('\n')+1
        detector = min((n for n in ast.walk(tree) if isinstance(n, ast.Try) and n.lineno > start),key=lambda n:n.lineno)
        checkpoints=[];completed=[]
        ns = dict(now=dt.datetime.now(dt.timezone.utc), dt=dt, alerts={},
                  checkpoint=checkpoints.append, DetectorDeadline=TimeoutError,
                  detector_completed=completed.append,
                  detector_failed=lambda key,error: self.fail(f'{key}: {error}'),
                  tail_lines=lambda path, limit: Path(path).read_text().splitlines()[-limit:])
        exec(compile(ast.Module(body=[detector], type_ignores=[]), '<actual-dispatch-detector>', 'exec'), ns)
        self.assertEqual(checkpoints,[7])
        self.assertEqual(completed,['watchdog-detector-7'])
        return ns['alerts']

    def test_g112_current_uncertain_dispatch_reaches_actual_watchdog(self):
        self.run_bridge(DISPATCH_RC='1')
        self.state['pr']['head']['sha'] = 'c'*40
        (self.c/'pool').write_text('session\nsession2\n')
        self.run_bridge(DISPATCH_RC='1')
        self.assertIn('review-dispatch', self.dispatch_alerts())
        events = [json.loads(line) for line in (self.c/'dispatch-outcomes.jsonl').read_text().splitlines()]
        self.assertEqual([e['outcome'] for e in events], ['uncertain', 'uncertain'])
        self.assertTrue((self.c/'uncertain/session').exists())

    def test_g112_missing_policy_deferral_reaches_actual_watchdog(self):
        self.busy()
        self.state['pr']['head']['sha'] = 'c'*40
        (self.c/'pool').write_text('session\nsession2\n')
        (self.c/'system.md').unlink()
        self.run_bridge(); self.run_bridge()
        self.assertIn('review-dispatch', self.dispatch_alerts())
        events = [json.loads(line) for line in (self.c/'dispatch-outcomes.jsonl').read_text().splitlines()]
        self.assertTrue(all(e['attempt'] == '' for e in events), 'a deferral borrowed another job identity')


if __name__ == '__main__':
    unittest.main()
