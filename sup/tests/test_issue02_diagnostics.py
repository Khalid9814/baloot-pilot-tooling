"""Operational identities stay stable while retained evidence stays complete."""
import copy
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
from sup.agreement_producer_parts import monitoring, reporting
from sup import plan_remedy
from sup.plan_next_parts import action_report, admission_snapshot, publication as plan_publication


class Diagnostics(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.state=Path(self.tmp.name)
        def write(path,row):path.write_text(json.dumps(row))
        self.write=write
        self.context=dict(Path=Path,time=time,json=json,atomic_json=write)

    def report(self, temporary):
        return dict(result='PACKET_REQUEST',packet_requests=[dict(slice_id='S1',request='AGREEMENT',
                    reason_code='AGREEMENT_MISSING',source_artifact='S1/agreement.md',
                    why=temporary+'/agreement.md missing')])

    def test_replay_scratch_names_do_not_change_identity_or_main_reason(self):
        first=self.report('/tmp/agreement-replay-first')
        second=self.report('/tmp/agreement-replay-second')
        self.assertEqual(action_report.semantic_identity({'_source_sha256':'a'*64},first),
                         action_report.semantic_identity({'_source_sha256':'a'*64},second))
        self.assertEqual(action_report.diagnostic_lines(first),action_report.diagnostic_lines(second))
        self.assertNotIn('/tmp/',str(action_report.diagnostic_lines(first)))
        self.assertIn('/tmp/',first['packet_requests'][0]['why'])
        self.assertEqual(action_report.severity(first),'WARN')
        second['packet_requests'][0]['reason_code']='AGREEMENT_INVALID'
        self.assertEqual(action_report.severity(second),'CRIT')
        self.assertNotEqual(action_report.semantic_identity({},first),action_report.semantic_identity({},second))

    def test_replay_alert_identity_ignores_unrelated_input_snapshot_changes(self):
        report=self.report('/tmp/agreement-replay-one')
        plan={'_source_sha256':'a'*64}
        first=action_report.semantic_identity(plan,report)
        replay=self.report('/tmp/agreement-replay-two')
        self.assertEqual(first,action_report.semantic_identity(plan,replay))

    def test_action_publication_retains_exact_result_and_bounds_the_inline_summary(self):
        report=self.report('/tmp/agreement-replay-first')
        report['trace_files']={str(i):'a'*64 for i in range(10000)}
        context=dict(Path=Path,json=json,os=os,tempfile=__import__('tempfile'))
        plan_publication.publish_action(context,self.state,{'_source_sha256':'a'*64},report,'b'*64)
        saved=json.loads((self.state/'plan-next-action.json').read_text())
        self.assertEqual(saved['input_sha256'],'b'*64)
        self.assertEqual(len(saved['result_sha256']),64)
        self.assertLess(len(json.dumps(saved)),3000)
        self.assertNotIn('trace_files',saved['details'])
        raw=(self.state/saved['result_path']).read_bytes()
        self.assertEqual(len(raw),saved['result_bytes'])
        self.assertEqual(hashlib.sha256(raw).hexdigest(),saved['result_sha256'])
        self.assertEqual(json.loads(raw),report)
        first_identity=saved['identity']
        plan_publication.publish_action(context,self.state,{'_source_sha256':'a'*64},report,'c'*64)
        updated=json.loads((self.state/'plan-next-action.json').read_text())
        self.assertEqual(updated['identity'],first_identity)
        self.assertEqual(updated['input_sha256'],'c'*64)
        recovered=plan_remedy.report_from_prep(self.state/'plan-next-action.json',
                                               selection='NO_TASK',chooser_rc=1,state=self.state)
        self.assertEqual(recovered,report)

    def test_diagnostic_line_count_is_bounded_and_points_to_retained_result(self):
        report=dict(skipped=[dict(slice_id=f'S{i}',reason='lock held: '+str(i)) for i in range(1000)])
        lines=action_report.diagnostic_lines(report)
        self.assertEqual(len(lines),action_report.MAX_DIAGNOSTIC_LINES)
        self.assertIn('additional diagnostic lines omitted',lines[-1])

    def test_agreed_queue_blocker_precedes_unrelated_missing_packet(self):
        report=self.report('/tmp/replay')
        report['ready_blockers']=[dict(slice_id='OWNER',request='BLOCKED',reason_code='READINESS_BLOCKED',
                                       details=['queue packet bad.md has no EXPECTED_FILES'])]
        lines=action_report.diagnostic_lines(report)
        self.assertIn('OWNER',lines[0]);self.assertIn('EXPECTED_FILES',lines[0])
        self.assertIn('S1',lines[1])

    def test_different_hard_causes_do_not_share_one_alert_identity(self):
        pairs=[({'result':'ERROR','reason':'queue schema invalid'},
                {'result':'ERROR','reason':'Git observation unavailable'}),
               ({'completion_problems':{'S1':'receipt missing'}},
                {'completion_problems':{'S1':'receipt digest wrong'}}),
               ({'lock_violations':['A held by X']},{'lock_violations':['B held by Y']})]
        pairs += [({'result':'NONE','lock_recovery':['lock maintenance unavailable: malformed lock']},
                   {'result':'NONE','lock_recovery':['lock maintenance unavailable: I/O failure']}),
                  ({'ambiguous_completions':['S1']},{'ambiguous_completions':['S2']})]
        for first,second in pairs:
            with self.subTest(first=first):
                self.assertNotEqual(action_report.semantic_identity({},first),action_report.semantic_identity({},second))
        self.assertEqual(action_report.severity(dict(result='ERROR',reason='queue schema invalid')),'CRIT')
        self.assertEqual(action_report.severity(dict(ready_blockers=[dict(severity='WARN')])),'WARN')
        self.assertEqual(action_report.severity(dict(ready_blockers=[dict(severity='CRIT')])),'CRIT')
        self.assertEqual(action_report.severity(dict(lock_recovery=['lock maintenance unavailable: I/O failure'])),'CRIT')
        self.assertEqual(action_report.severity(dict(ambiguous_completions=['S1'])),'CRIT')

    def test_write_and_admission_waits_age_independently_without_alert_churn(self):
        report=dict(packet_requests=[dict(slice_id='WRITE',request='WRITE',why='packet absent')],
                    ready_blockers=[dict(slice_id='OWNER',request='BLOCKED',reason_code='READINESS_BLOCKED',details=['queue'])])
        monitoring.observe_wait(self.context,self.state,report,100)
        monitoring.observe_wait(self.context,self.state,copy.deepcopy(report),200)
        rows=json.loads((self.state/'agreement-wait.json').read_text())['waits']
        self.assertEqual({k:r['since'] for k,r in rows.items()},{'WRITE':100,'OWNER':100})
        first=monitoring.wait_alerts(self.context,self.state,2001)
        second=monitoring.wait_alerts(self.context,self.state,9001)
        self.assertEqual(first,second)
        self.assertIn('WRITE',first['agreement-wait'][1]);self.assertIn('OWNER',first['agreement-wait'][1])
        monitoring.observe_wait(self.context,self.state,dict(result='NONE'),9100)
        self.assertFalse((self.state/'agreement-wait.json').exists())

    def test_another_slice_success_cannot_clear_failed_slice(self):
        reporting.publish_results(self.state,[dict(slice_id='S1',status='failed',reason='failure')],self.write)
        reporting.publish_results(self.state,[dict(slice_id='S2',status='agreed')],self.write)
        saved=json.loads((self.state/'agreement-producer-alert.json').read_text())
        self.assertEqual(set(saved['failures']),{'S1'})
        reporting.publish_results(self.state,[dict(slice_id='S1',status='agreed')],self.write)
        self.assertFalse((self.state/'agreement-producer-alert.json').exists())

    def test_producer_failure_identity_changes_with_cause_but_not_replay_directory(self):
        def publish(reason):
            reporting.publish_results(self.state,[dict(slice_id='S1',status='failed',reason=reason)],self.write)
            return json.loads((self.state/'agreement-producer-alert.json').read_text())['reason']
        first=publish('missing /tmp/agreement-replay-one/inputs.md')
        self.assertEqual(first,publish('missing /tmp/agreement-replay-two/inputs.md'))
        self.assertNotEqual(first,publish('invalid exact packet assent'))

    def test_large_trace_inventories_remain_in_artifact_not_summary(self):
        raw=dict(slice_id='S1',status='failed',directory='/retained/round',reason='x'*10000,
                 rounds=[dict(trace_files={str(i):'a'*64 for i in range(10000)})])
        summary=reporting.summaries([raw])
        self.assertLess(len(json.dumps(summary)),1000)
        self.assertEqual(summary[0]['directory'],'/retained/round')
        self.assertEqual(len(raw['rounds'][0]['trace_files']),10000)
        self.assertEqual(len(summary[0]['reason_sha256']),64)
        reporting.publish_results(self.state,[raw],self.write)
        retained=json.loads((self.state/'agreement-producer-alert.json').read_text())
        reference=retained['failures']['S1']['diagnostic_ref']
        self.assertEqual(reference['path'],'agreement-producer-errors/'+hashlib.sha256(b'S1').hexdigest()+'.json')
        details=(self.state/reference['path']).read_bytes()
        self.assertEqual(hashlib.sha256(details).hexdigest(),reference['sha256'])
        self.assertEqual(json.loads(details)['reason'],raw['reason'])
        self.assertNotIn('diagnostic_reason',retained['failures']['S1'])
        self.assertLess(len(retained['reason']),200)

    def test_input_refresh_summary_preserves_the_original_full_diagnostic(self):
        original='input refresh failed: '+('detail '*200)
        message,reference=reporting.diagnostic_record(self.state,'S1',ValueError(original),self.write,
                                                      prefix='AGREEMENT input refresh')
        before=(self.state/reference['path']).read_bytes()
        reporting.publish_results(self.state,[dict(slice_id='S1',status='failed',reason=message,
                                                   diagnostic_ref=reference)],self.write)
        saved=json.loads((self.state/'agreement-producer-alert.json').read_text())
        retained=saved['failures']['S1']['diagnostic_ref']
        after=(self.state/retained['path']).read_bytes()
        self.assertEqual(after,before)
        self.assertEqual(hashlib.sha256(after).hexdigest(),retained['sha256'])
        self.assertEqual(json.loads(after)['reason'],original)

    def test_old_unknown_error_is_not_erased_by_new_success(self):
        (self.state/'agreement-producer-alert.json').write_text(json.dumps(dict(reason='retained old failure')))
        reporting.publish_results(self.state,[dict(slice_id='S1',status='agreed')],self.write)
        row=json.loads((self.state/'agreement-producer-alert.json').read_text())
        self.assertEqual(row['failures']['legacy']['reason'],'retained old failure')

    def test_normal_resolution_unlink_is_not_an_unreadable_telemetry_incident(self):
        with patch.object(Path,'read_text',side_effect=FileNotFoundError('concurrent successful resolution')):
            self.assertEqual(monitoring.wait_alerts(self.context,self.state,100),{})
            monitoring.observe_wait(self.context,self.state,self.report('/tmp/replay'),100)

    def test_broken_health_record_cannot_erase_the_new_failure_diagnostic(self):
        alert=self.state/'agreement-producer-alert.json';alert.write_text('corrupt historical health record')
        message=reporting.report_failure(self.state,'S1',ValueError('new failure '*1000),self.write)
        self.assertIn('health publication unavailable',message)
        self.assertEqual(alert.read_text(),'corrupt historical health record')
        files=list((self.state/'agreement-producer-errors').glob('*.json'))
        self.assertEqual(len(files),1)
        self.assertEqual(json.loads(files[0].read_text())['reason'],'new failure '*1000)

    def test_invalid_health_shapes_preserve_prior_bytes_and_full_failure(self):
        for invalid in ([],None,{'reason':[]},{'failures':[]},{'failures':{'S1':[]}}):
            with self.subTest(invalid=invalid):
                path=self.state/'agreement-producer-alert.json';raw=json.dumps(invalid);path.write_text(raw)
                message=reporting.report_failure(self.state,'S1',ValueError('complete new cause'),self.write)
                self.assertIn('health publication unavailable: ValueError',message)
                self.assertEqual(path.read_text(),raw)
                self.assertLess(len(message),2000)

    def test_invalid_wait_shapes_are_unknown_instead_of_crashing_or_clearing(self):
        for invalid in ([],None,{'waits':[]},{'waits':{'S1':[]}},
                        {'waits':{'S1':{'since':float('nan')}}},
                        {'waits':{'S1':{'since':10**400}}}):
            with self.subTest(invalid=invalid):
                path=self.state/'agreement-wait.json';raw=json.dumps(invalid);path.write_text(raw)
                alerts=monitoring.wait_alerts(self.context,self.state,100)
                self.assertEqual(alerts['agreement-producer'][0],'WARN')
                with self.assertRaises(ValueError):
                    monitoring.observe_wait(self.context,self.state,self.report('/tmp/replay'),100)
                self.assertEqual(path.read_text(),raw)


class SelectedEvidence(unittest.TestCase):
    def test_only_selected_completed_generation_is_pinned_and_tamper_is_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);selected=root/'S1';selected.mkdir()
            (selected/'packet.md').write_text('exact packet')
            (selected/'debate.json').write_text('retained exact debate')
            unrelated=root/'.rounds/S2/round-old';unrelated.mkdir(parents=True)
            for i in range(1000):(unrelated/str(i)).write_bytes(b'history'*20)
            snapshots={};reads=[];original=Path.read_bytes
            def read(path):reads.append(path);return original(path)
            with patch.object(Path,'read_bytes',read):
                admission_snapshot.pin(snapshots,'S1',selected)
                (unrelated/'new').write_bytes(b'producer progress')
                admission_snapshot.unchanged(snapshots,'S1',selected)
            self.assertEqual(len(reads),4)
            self.assertTrue(all(path.is_relative_to(selected) for path in reads))
            (selected/'packet.md').write_text('tampered')
            with self.assertRaisesRegex(ValueError,'changed during admission'):
                admission_snapshot.unchanged(snapshots,'S1',selected)

    def test_advisory_status_changes_are_distinct_from_selected_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);(root/'packet.md').write_text('packet')
            snapshots={};admission_snapshot.pin(snapshots,'S1',root)
            (root/'status.json').write_text('updated operational summary')
            admission_snapshot.unchanged(snapshots,'S1',root)
            (root/'added-evidence').write_text('unexpected')
            with self.assertRaises(ValueError):admission_snapshot.unchanged(snapshots,'S1',root)
