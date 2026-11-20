"""Legacy chooser skips retain actionable evidence beyond the display budget."""
import json
import hashlib
from types import SimpleNamespace
from unittest.mock import patch

from sup.tests import test_plan_enforcement as fixture
from plan_completion import Completion
from sup.plan_next_parts import action_report


class CompletionSkipActions(fixture.Base):
    def saved_action(self):
        saved=json.loads((self.state/'plan-next-action.json').read_text())
        raw=(self.state/saved['result_path']).read_bytes()
        self.assertEqual(len(raw),saved['result_bytes'])
        self.assertEqual(hashlib.sha256(raw).hexdigest(),saved['result_sha256'])
        saved['result']=json.loads(raw)
        return saved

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
        saved=self.saved_action()
        self.assertEqual(saved['severity'],'CRIT')
        self.assertIn(sid+': evidence unresolved:',saved['reason'])
        self.assertIn(cause,saved['reason'])
        self.assertNotIn('agreement-replay-'+replay,saved['reason'])
        self.assertIn(str(error),saved['result']['actionable_skips'][0]['reason'])
        return saved

    def test_real_completion_observation_is_critical_and_survives_display_truncation(self):
        saved=self.observation(max_reasons=1)
        self.assertEqual(saved['result']['skipped'],[dict(slice_id='DONE',reason='status MERGED')])
        self.assertEqual(saved['result']['skipped_total'],2)
        self.assertEqual(saved['result']['actionable_skips'][0]['slice_id'],'S')

    def test_cause_and_slice_change_identity_but_replay_location_does_not(self):
        first=self.observation()
        self.assertEqual(first['identity'],self.observation(replay='two')['identity'])
        self.assertEqual(first['reason'],self.observation(replay='three')['reason'])
        self.assertNotEqual(first['identity'],self.observation(cause='receipt digest invalid')['identity'])
        self.assertNotEqual(first['identity'],self.observation(sid='OTHER')['identity'])

    def test_mixed_completion_problems_and_skips_keep_stable_published_reason(self):
        records=[]
        for location in ('first','second'+'x'*400):
            reason='evidence unresolved: /tmp/agreement-replay-'+location+'/receipt.json unreadable'
            report=dict(result='NONE',completion_problems={'S':reason},
                        skipped=[dict(slice_id='S',reason=reason)])
            fixture.PN.publish_action(self.state,{},report)
            saved=self.saved_action()
            self.assertIn('agreement-replay-'+location,saved['result']['completion_problems']['S'])
            self.assertNotIn('agreement-replay-'+location,saved['reason'])
            records.append(saved)
        self.assertEqual(records[0]['identity'],records[1]['identity'])
        self.assertEqual(records[0]['reason'],records[1]['reason'])

    def test_lock_and_ambiguity_reasons_exclude_unrelated_verbose_progress(self):
        for cause,level in ((dict(lock_recovery=['blocked lock: S held by owner']),'WARN'),
                            (dict(lock_recovery=['lock maintenance unavailable: unreadable']),'CRIT'),
                            (dict(ambiguous_completions=['S: #1 and #2']),'CRIT')):
            records=[]
            for progress in ('DONE','status MERGED'):
                report=dict(result='NONE',skipped=[dict(slice_id='OTHER',reason=progress)]*500,**cause)
                fixture.PN.publish_action(self.state,{},report)
                saved=self.saved_action()
                self.assertEqual(saved['severity'],level)
                for values in cause.values():self.assertIn(values[0],saved['reason'])
                self.assertNotIn(progress,saved['reason'])
                self.assertEqual(len(saved['result']['skipped']),500)
                records.append(saved)
            self.assertEqual(records[0]['identity'],records[1]['identity'])
            self.assertEqual(records[0]['reason'],records[1]['reason'])

    def test_critical_ready_blocker_precedes_three_expected_waits(self):
        rows=[dict(slice_id='WAIT'+str(i),reason_code='READINESS_BLOCKED',severity='WARN',
                   details=['ordinary wait '+'x'*2000]) for i in range(3)]
        rows.append(dict(slice_id='HARD',reason_code='LOCK_OBSERVATION_FAILED',severity='CRIT',
                         details=['lock directory unreadable']))
        report=dict(result='NONE',ready_blockers=rows)
        fixture.PN.publish_action(self.state,{},report)
        saved=self.saved_action()
        self.assertEqual(saved['severity'],'CRIT')
        self.assertTrue(saved['reason'].startswith('plan-next action required: HARD: LOCK_OBSERVATION_FAILED'))
        self.assertEqual(saved['result']['ready_blockers'],rows)
        # A critical legacy observation must also precede ordinary readiness
        # waits from other slices, rather than being hidden by their length.
        report['ready_blockers']=rows[:3]
        report['skipped']=[dict(slice_id='OBS',reason='evidence unresolved: unreadable receipt')]
        fixture.PN.publish_action(self.state,{},report)
        saved=self.saved_action()
        self.assertTrue(saved['reason'].startswith('plan-next action required: OBS: evidence unresolved:'))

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
                saved=self.saved_action()
                self.assertEqual(saved['severity'],level)
                self.assertIn('S: '+reason,saved['reason'])
        report=dict(result='NONE',skipped=[dict(slice_id='S',reason='DONE')])
        self.assertFalse(action_report.actionable(report))
        fixture.PN.publish_action(self.state,{},report)
        self.assertFalse((self.state/'plan-next-action.json').exists())
