"""Legacy chooser skips retain actionable evidence beyond the display budget."""
import json
from types import SimpleNamespace
from unittest.mock import patch

from sup.tests import test_plan_enforcement as fixture
from plan_completion import Completion
from sup.plan_next_parts import action_report


class CompletionSkipActions(fixture.Base):
    def observation(self, sid='S', cause='receipt unreadable', replay='one', max_reasons=80):
        rows=[fixture.sl('DONE',1,status='MERGED'),fixture.sl(sid,2)]
        plan=dict(slices=rows,execution_policy=dict(completion_records=True))
        completion=Completion(plan,[],SimpleNamespace(merged=[]))
        env=self.env();env.completion=completion
        error=PermissionError('/tmp/agreement-replay-'+replay+'/receipt.json: '+cause)
        # Keep the real admission_problem exception boundary: this path does
        # not populate completion.problems, which previously hid its severity.
        with patch.object(completion,'done',return_value=False),patch.object(
                completion,'_admission_problem',side_effect=error):
            report=fixture.PN.evaluate(plan,[],env,max_reasons=max_reasons)
        self.assertEqual(report['result'],'NONE')
        self.assertEqual(report['completion_problems'],{})
        self.assertNotIn('slice',report)
        fixture.PN.publish_action(self.state,plan,report)
        saved=json.loads((self.state/'plan-next-action.json').read_text())
        self.assertEqual(saved['severity'],'CRIT')
        self.assertIn(sid+': evidence unresolved:',saved['reason'])
        self.assertIn(cause,saved['reason'])
        self.assertNotIn('agreement-replay-'+replay,saved['reason'])
        self.assertIn(str(error),saved['details']['actionable_skips'][0]['reason'])
        return saved

    def test_real_completion_observation_is_critical_and_survives_display_truncation(self):
        saved=self.observation(max_reasons=1)
        self.assertEqual(saved['details']['skipped'],[dict(slice_id='DONE',reason='status MERGED')])
        self.assertEqual(saved['details']['skipped_total'],2)
        self.assertEqual(saved['details']['actionable_skips'][0]['slice_id'],'S')

    def test_cause_and_slice_change_identity_but_replay_location_does_not(self):
        first=self.observation()
        self.assertEqual(first['identity'],self.observation(replay='two')['identity'])
        self.assertEqual(first['reason'],self.observation(replay='three')['reason'])
        self.assertNotEqual(first['identity'],self.observation(cause='receipt digest invalid')['identity'])
        self.assertNotEqual(first['identity'],self.observation(sid='OTHER')['identity'])

    def test_legacy_skip_classification_keeps_expected_contention_warn(self):
        cases=[('lock held: src/x <- PR #7','WARN'),
               ('overlap: lock acquisition refused/escalate: open PR holds a requested lock (identity is irrelevant)','WARN'),
               ('overlap: lock acquisition refused/escalate: lock held: src/x','WARN'),
               ('lock acquisition refused/escalate: lock directory unreadable','CRIT'),
               ('malformed dependency fields','CRIT'),
               ('evidence unresolved: receipt missing','CRIT')]
        for reason,level in cases:
            with self.subTest(reason=reason):
                report=dict(result='NONE',skipped=[dict(slice_id='S',reason=reason)])
                self.assertTrue(action_report.actionable(report))
                self.assertEqual(action_report.severity(report),level)
                fixture.PN.publish_action(self.state,{},report)
                saved=json.loads((self.state/'plan-next-action.json').read_text())
                self.assertEqual(saved['severity'],level)
                self.assertIn('S: '+reason,saved['reason'])
        report=dict(result='NONE',skipped=[dict(slice_id='S',reason='DONE')])
        self.assertFalse(action_report.actionable(report))
        fixture.PN.publish_action(self.state,{},report)
        self.assertFalse((self.state/'plan-next-action.json').exists())
