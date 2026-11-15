"""Ready/undo/rekick journals with real shared server-event receipt verification."""
from contextlib import ExitStack
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import sys
from pathlib import Path as _Path
sys.path.insert(0,str(_Path(__file__).resolve().parents[1]))
import ci_contract as contract
import merge_slot as slot
from plan_evidence_parts import github_mutations as m

HEAD='a'*40
STAMP='2026-11-12T00:00:00Z'


class ReadyMutations(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);(self.root/'current').write_text('7 /fixture/slot\n')
        self.target=dict(number=7,state='open',draft=False,head=dict(sha=HEAD))
        self.event=dict(id='old',createdAt='2026-11-11T00:00:00Z')
        self.actions=[];self.outcomes={};self.apply={};self.visible=True
        stack=ExitStack();self.addCleanup(stack.close)
        stack.enter_context(patch.dict('os.environ',BALOOT2_SHADOW='0'))
        stack.enter_context(patch.object(slot,'run',side_effect=self.transport))
        self.candidate=stack.enter_context(patch.object(slot,'candidate',side_effect=lambda *a:dict(self.target)))
        self.review=stack.enter_context(patch.object(slot,'review_pass',return_value=True))
        self.threads=stack.enter_context(patch.object(slot,'threads_resolved',return_value=True))
        stack.enter_context(patch.object(slot,'pages',return_value=[]))
        self.git=stack.enter_context(patch.object(slot,'git',return_value=''))
        stack.enter_context(patch.object(contract,'timestamp',return_value=STAMP))
        self.clock=stack.enter_context(patch.object(m.time,'time',return_value=100))
    @property
    def proof(self):return self.root/f'ready-head-7-{HEAD}.json'
    def transport(self,argv):
        if argv[:3]==['gh','pr','ready']:
            action='undo' if '--undo' in argv else 'ready';self.actions.append(action)
            if self.apply.get(action,True):
                self.target['draft']=action=='undo'
                if action=='ready':self.event=dict(id='new',createdAt='2026-11-12T00:00:05Z')
            result=self.outcomes.get(action,m.Outcome(m.CONFIRMED,'server accepted'))
            if isinstance(result,Exception):raise result
            return result
        if 'graphql' in argv:
            return json.dumps(dict(data=dict(repository=dict(pullRequest=dict(
                headRefOid=HEAD,isDraft=self.target['draft'],timelineItems=dict(nodes=[self.event] if self.visible else []))))))
        if argv[0]=='bash':return ''
        if '/actions/runs?' in str(argv):return json.dumps(dict(total_count=0,workflow_runs=[]))
        return json.dumps(self.target)
    def invoke(self,mode='recover'):return contract.request_ready(self.root,7,HEAD,'/fixture/repo',mode=mode)

    def test_undo_429_retries_only_after_backoff_then_uses_server_ready_receipt(self):
        self.apply['undo']=False;self.outcomes['undo']=m.Outcome(m.REJECTED,'http-rate-limit',True,60)
        with self.assertRaises(ValueError):self.invoke()
        self.clock.return_value=120
        with self.assertRaisesRegex(ValueError,'backoff'):self.invoke()
        self.assertEqual(self.actions,['undo'])
        self.clock.return_value=160;self.apply['undo']=True;self.outcomes.pop('undo')
        self.assertEqual(self.invoke(),'recovered')
        self.assertEqual(self.actions,['undo','undo','ready'])
        self.assertEqual(json.loads(self.proof.read_text())['event_id'],'new')
        self.assertEqual(self.invoke(),'present')
        self.assertEqual(self.actions,['undo','undo','ready'])

    def test_lost_ready_response_observes_event_and_does_not_duplicate(self):
        self.outcomes['ready']=ValueError('HTTP 429 is not structured evidence')
        self.assertEqual(self.invoke(),'recovered')
        self.assertEqual(self.actions,['undo','ready'])
        self.assertEqual(json.loads(self.proof.read_text())['event_id'],'new')

    def test_undo_uncertain_never_resends_and_deadline_is_durable(self):
        self.apply['undo']=False;self.outcomes['undo']=m.Outcome(m.UNCERTAIN,'server error')
        with self.assertRaises(ValueError):self.invoke()
        self.clock.return_value=1001
        with self.assertRaisesRegex(ValueError,'supervisor'):self.invoke()
        self.assertEqual(self.actions,['undo']);self.assertFalse(self.proof.exists())
        journal=json.loads((self.root/f'ready-recovery-7-{HEAD}.json').read_text())
        self.assertTrue(journal['undo_mutation']['escalated'])
        alerts=list(self.root.glob('ESCALATE-mutation-*.json'))
        self.assertEqual(len(alerts),1);self.assertEqual(json.loads(alerts[0].read_text())['identity']['action'],'undo')
        self.target['draft']=True
        self.assertEqual(self.invoke(),'recovered')  # observed undo, then the distinct ready action
        self.assertEqual(self.actions,['undo','ready'])
        self.assertEqual(list(self.root.glob('ESCALATE-mutation-*.json')),[])

    def test_delayed_normal_event_recovery_never_creates_undo_cycle(self):
        self.target['draft']=True;self.visible=False
        with self.assertRaises(ValueError):self.invoke('normal')
        self.assertEqual(self.actions,['ready']);self.assertFalse(self.proof.exists())
        self.visible=True
        self.assertEqual(self.invoke('recover'),'recovered')
        self.assertEqual(self.actions,['ready']);self.review.assert_not_called()
        self.candidate.assert_called();self.threads.assert_called()
        self.git.assert_called_with('/fixture/repo','merge-base','--is-ancestor','origin/main',HEAD)

    def test_normal_rejection_reenters_shell_gate_before_retry(self):
        self.target['draft']=True;self.apply['ready']=False
        self.outcomes['ready']=m.Outcome(m.REJECTED,'http-rate-limit',True,60)
        with self.assertRaises(ValueError):self.invoke('normal')
        self.clock.return_value=160
        self.assertEqual(self.invoke('recover'),'normal-draft')
        self.assertEqual(self.actions,['ready']);self.assertFalse(self.proof.exists())

    def test_rekick_replaces_old_server_event_and_never_reuses_it(self):
        self.proof.write_text(json.dumps(dict(pr=7,head=HEAD,event_id='old',ready_at='2026-11-11T00:00:00Z')))
        self.assertEqual(self.invoke('rekick'),'recovered')
        self.assertEqual(json.loads(self.proof.read_text())['event_id'],'new')
        self.assertEqual(self.invoke('rekick'),'present');self.assertEqual(self.actions,['undo','ready'])
        self.review.assert_called();self.threads.assert_called()

    def test_rekick_pending_draft_is_resumed_before_old_proof_shortcut(self):
        self.proof.write_text(json.dumps(dict(pr=7,head=HEAD,event_id='old')))
        self.apply['ready']=False;self.outcomes['ready']=m.Outcome(m.UNCERTAIN,'response lost')
        with self.assertRaises(ValueError):self.invoke('rekick')
        with self.assertRaises(ValueError):self.invoke('recover')
        self.assertEqual(self.actions,['undo','ready'])
        self.target['draft']=False;self.event=dict(id='new',createdAt='2026-11-12T00:00:05Z')
        self.assertEqual(self.invoke('recover'),'recovered')
        self.assertEqual(self.actions,['undo','ready'])

    def test_refused_request_never_publishes_receipt_for_someone_elses_transition(self):
        self.target['draft']=True;self.apply['ready']=False
        self.outcomes['ready']=m.Outcome(m.REJECTED,'invalid')
        with self.assertRaises(ValueError):self.invoke('normal')
        self.target['draft']=False;self.event=dict(id='other',createdAt='2026-11-12T00:00:05Z')
        with self.assertRaisesRegex(ValueError,'unowned'):self.invoke('recover')
        self.assertFalse(self.proof.exists());self.assertEqual(self.actions,['ready'])

    def test_changed_slot_head_base_review_or_threads_never_mutates(self):
        for kind in ('slot','head','base','review','threads'):
            with self.subTest(kind=kind):
                (self.root/'current').write_text(('8' if kind=='slot' else '7')+' /fixture/slot\n')
                self.candidate.side_effect=lambda *a:dict(self.target,head=dict(sha='b'*40 if kind=='head' else HEAD))
                self.git.side_effect=ValueError('stale base') if kind=='base' else None
                self.review.return_value=kind!='review';self.threads.return_value=kind!='threads'
                with self.assertRaises(ValueError):self.invoke()
        self.assertEqual(self.actions,[]);self.assertFalse(self.proof.exists())

    def test_api_outage_does_not_hide_expired_pending_mutation(self):
        self.apply['undo']=False;self.outcomes['undo']=m.Outcome(m.UNCERTAIN,'lost response')
        with self.assertRaises(ValueError):self.invoke()
        self.clock.return_value=1001
        with patch.object(slot,'run',side_effect=ValueError('API unavailable')),self.assertRaises(ValueError):self.invoke()
        self.assertEqual(self.actions,['undo']);self.assertEqual(len(list(self.root.glob('ESCALATE-mutation-*.json'))),1)

    def test_cli_normal_ready_never_reports_success_before_server_event(self):
        import io
        import sys
        self.target['draft']=True;self.visible=False
        argv=['ci_contract.py','request-ready','--state',str(self.root),'--pr','7','--head',HEAD,'--repo','/fixture/repo']
        with patch.object(sys,'argv',argv),patch('sys.stderr',new=io.StringIO()):
            self.assertEqual(contract.main(),2)
        self.assertFalse(self.proof.exists());self.assertEqual(self.actions,['ready'])
        self.visible=True
        with patch.object(sys,'argv',argv),patch('sys.stdout',new=io.StringIO()):
            self.assertEqual(contract.main(),0)
        self.assertEqual(json.loads(self.proof.read_text())['event_id'],'new')
        self.assertEqual(self.actions,['ready'])

    def test_cached_receipt_does_not_claim_draft_was_marked_ready(self):
        self.target['draft']=True
        self.proof.write_text(json.dumps(dict(pr=7,head=HEAD,event_id='old')))
        with self.assertRaisesRegex(ValueError,'target is draft'):self.invoke('normal')
        self.assertEqual(self.actions,[])

    def test_rate_limited_graphql_error_after_commit_waits_for_event_without_resend(self):
        import subprocess
        from sup.tests.test_github_mutation_outcomes import http
        error=dict(type='RATE_LIMITED',message='nested resolver rate limited after mutation commit')
        variants=[dict(data=None,errors=[error]),
                  dict(data=None,errors=[dict(error,path=['markPullRequestReadyForReview','pullRequest'])]),
                  dict(errors=[error])]
        base=self.root
        for index,body in enumerate(variants):
            with self.subTest(body=body):
                self.root=base/str(index);self.root.mkdir();(self.root/'current').write_text('7 /fixture/slot\n')
                self.target=dict(number=7,state='open',draft=True,head=dict(sha=HEAD),node_id='PR_fixture')
                self.visible=False;self.actions=[]
                def post_commit(command,**kwargs):
                    self.actions.append('ready')
                    self.target['draft']=False
                    self.event=dict(id='new-'+str(index),createdAt='2026-11-12T00:00:05Z')
                    return subprocess.CompletedProcess(command,1,http(200,body),'GraphQL execution error')
                def transport(argv):
                    if argv[:3]==['gh','pr','ready']:
                        return m.transport(argv,self.transport)
                    return self.transport(argv)
                with patch.object(slot,'run',side_effect=transport),patch.object(m.subprocess,'run',side_effect=post_commit) as effect:
                    with self.assertRaisesRegex(ValueError,'observe only'):self.invoke('normal')
                    journal=json.loads((self.root/f'ready-normal-7-{HEAD}.json').read_text())
                    self.assertEqual(journal['ready_mutation']['attempts'][0]['kind'],m.UNCERTAIN)
                    self.assertFalse(journal['ready_mutation']['attempts'][0]['transient'])
                    self.clock.return_value=200
                    with self.assertRaisesRegex(ValueError,'observe only'):self.invoke('recover')
                    self.assertFalse(self.proof.exists());self.assertEqual(effect.call_count,1)
                    self.visible=True
                    self.assertEqual(self.invoke('recover'),'recovered')
                    self.assertEqual(json.loads(self.proof.read_text())['event_id'],'new-'+str(index))
                    self.assertEqual(effect.call_count,1);self.assertEqual(self.actions,['ready'])
                    self.assertEqual(self.invoke('recover'),'present');self.assertEqual(effect.call_count,1)

    def test_cross_purpose_pending_ready_keeps_original_budget_after_loss_or_crash(self):
        base=self.root
        for origin in ('normal','recover'):
            for interruption in ('lost-response','postcommit-crash'):
                with self.subTest(origin=origin,interruption=interruption):
                    self.root=base/(origin+'-'+interruption);self.root.mkdir()
                    (self.root/'current').write_text('7 /fixture/slot\n')
                    self.target=dict(number=7,state='open',draft=origin=='normal',head=dict(sha=HEAD))
                    self.actions=[];committed=[]
                    def hidden_commit(argv):
                        if argv[:3]==['gh','pr','ready'] and '--undo' not in argv:
                            self.actions.append('ready');committed.append(True)
                            # GitHub committed, but subsequent state/event reads lag.
                            if interruption=='postcommit-crash':raise SystemExit('crash after GitHub commit')
                            return m.Outcome(m.UNCERTAIN,'lost response after commit')
                        return self.transport(argv)
                    with patch.object(slot,'run',side_effect=hidden_commit):
                        with self.assertRaises(SystemExit if interruption=='postcommit-crash' else ValueError):self.invoke(origin)
                    purpose='normal' if origin=='normal' else 'recovery'
                    path=self.root/f'ready-{purpose}-7-{HEAD}.json';before=path.read_bytes()
                    recorded=json.loads(before);identity=recorded['ready_mutation']['identity']
                    names=sorted(p.name for p in self.root.glob('ready-*.json'))
                    for other in (('recover','rekick') if origin=='normal' else ('normal','rekick')):
                        if origin=='normal' and other=='recover':self.assertEqual(self.invoke(other),'normal-draft')
                        else:
                            with self.assertRaisesRegex(ValueError,'pending Ready action'):self.invoke(other)
                        self.assertEqual(path.read_bytes(),before)
                        self.assertEqual(sorted(p.name for p in self.root.glob('ready-*.json')),names)
                    self.assertEqual(self.actions,['ready'] if origin=='normal' else ['undo','ready'])
                    self.assertEqual(committed,[True]);self.assertFalse(self.proof.exists())
                    self.target['draft']=False;self.event=dict(id='committed',createdAt='2026-11-12T00:00:05Z')
                    self.assertEqual(self.invoke('recover'),'recovered')
                    final=json.loads(path.read_text())
                    self.assertEqual(final['ready_mutation']['identity'],identity)
                    self.assertEqual(final['ready_mutation']['attempts'],recorded['ready_mutation']['attempts'])
                    self.assertEqual(final['ready_mutation']['deadline'],recorded['ready_mutation']['deadline'])
                    self.assertEqual(self.actions,['ready'] if origin=='normal' else ['undo','ready'])
                    self.assertEqual(json.loads(self.proof.read_text())['event_id'],'committed')

    def test_abandoned_empty_purpose_journals_cannot_hijack_existing_recovery(self):
        self.apply['ready']=False;self.outcomes['ready']=m.Outcome(m.UNCERTAIN,'response lost')
        with self.assertRaises(ValueError):self.invoke('recover')
        for name in ('normal','rekick'):
            (self.root/f'ready-{name}-7-{HEAD}.json').write_text(json.dumps(dict(
                version=1,pr=7,head=HEAD,undo_requested=False,ready_requested=False)))
        with self.assertRaisesRegex(ValueError,'observe only'):self.invoke('recover')
        self.assertEqual(self.actions,['undo','ready'])
        self.target['draft']=False;self.event=dict(id='later',createdAt='2026-11-12T00:00:05Z')
        self.assertEqual(self.invoke('recover'),'recovered')
        self.assertEqual(self.actions,['undo','ready'])

    def test_crash_after_receipt_before_journal_completion_reconciles_same_owner(self):
        self.target['draft']=True
        original=m.confirm
        def crash(record,*args):
            if record['identity']['action']=='ready':raise SystemExit('receipt saved; journal not complete')
            return original(record,*args)
        with patch.object(m,'confirm',side_effect=crash),self.assertRaises(SystemExit):self.invoke('normal')
        self.assertTrue(self.proof.exists());self.assertEqual(self.actions,['ready'])
        with self.assertRaisesRegex(ValueError,'pending Ready action'):self.invoke('rekick')
        self.assertEqual(self.invoke('recover'),'recovered')
        journal=json.loads((self.root/f'ready-normal-7-{HEAD}.json').read_text())
        self.assertTrue(journal['complete']);self.assertEqual(self.actions,['ready'])

    def test_shadow_all_ready_modes_leave_no_reservation_and_explicit_mock_optin_works(self):
        import os
        self.target['draft']=True
        for value in (None,'1'):
            with self.subTest(value=value),patch.dict(os.environ):
                if value is None:os.environ.pop('BALOOT2_SHADOW',None)
                else:os.environ['BALOOT2_SHADOW']=value
                for mode in ('normal','recover','rekick'):
                    with patch.object(m.subprocess,'run') as execute,self.assertRaisesRegex(ValueError,'shadow mode'):
                        self.invoke(mode)
                    execute.assert_not_called()
                self.assertEqual(self.actions,[]);self.assertFalse(self.proof.exists())
                self.assertEqual(sorted(p.name for p in self.root.iterdir()),['current'])
        self.assertEqual(self.invoke('normal'),'recovered')
        self.assertEqual(self.actions,['ready']);self.assertEqual(json.loads(self.proof.read_text())['event_id'],'new')

    def test_shadow_mode_change_cannot_mutate_an_existing_pending_journal(self):
        import os
        self.target['draft']=True;self.apply['ready']=False
        self.outcomes['ready']=m.Outcome(m.UNCERTAIN,'response lost')
        with self.assertRaises(ValueError):self.invoke('normal')
        before={p.name:p.read_bytes() for p in self.root.iterdir() if p.is_file()}
        self.clock.return_value=1001  # shadow must not even rewrite deadline/escalation state
        for value in (None,'1'):
            with self.subTest(value=value),patch.dict(os.environ):
                if value is None:os.environ.pop('BALOOT2_SHADOW',None)
                else:os.environ['BALOOT2_SHADOW']=value
                for mode in ('normal','recover','rekick'):
                    with self.assertRaisesRegex(ValueError,'shadow mode'):self.invoke(mode)
                self.assertEqual({p.name:p.read_bytes() for p in self.root.iterdir() if p.is_file()},before)
                self.assertEqual(self.actions,['ready'])

    def test_shadow_cli_suppression_is_not_success(self):
        import io
        import sys
        self.target['draft']=True
        argv=['ci_contract.py','request-ready','--state',str(self.root),'--pr','7','--head',HEAD,'--repo','/fixture/repo']
        with patch.dict('os.environ',BALOOT2_SHADOW='1'),patch.object(sys,'argv',argv),patch('sys.stderr',new=io.StringIO()):
            self.assertEqual(contract.main(),2)
        self.assertEqual(self.actions,[]);self.assertFalse(self.proof.exists())
        self.assertEqual(sorted(p.name for p in self.root.iterdir()),['current'])
