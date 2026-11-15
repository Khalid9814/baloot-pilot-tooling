"""Hosted parent transport tests over real routed current source and admission."""
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
from sup.tests.scope_authority_fixture import AuthorityFixture
from scope_production import remedy,waiting
from scope_production.phases import Deferred
from plan_remedy import reservation,load_allowed


class ScopeChildTransport(AuthorityFixture):
    def setUp(self):
        super().setUp();self.now=1000
        self.a=SimpleNamespace(base=self.f.base,root=self.state,state=self.state,repo=self.f.root,
            plan=self.f.root/'master-plan-v53.json',completions=self.f.root/'plan-completions.tsv',
            ledger=self.f.root/'claude-ledger.md',chain=self.f.root/'owner-answers.chain.tsv',
            config=None,scope_config=None,scope_proof_catalog=None,codex_model='fake-Codex',claude_model='fake-Claude')
        self.selected=self.plan();self.row=next(s for s in self.selected['slices'] if s['slice_id']=='CHILD')

    def observation(self,level='green'):
        (self.state/'load-level').write_text('LEVEL='+level+'\nSLOTS=5\nVITEST_WORKERS=4\nUPDATED='+str(self.now)+'\nSINCE=1\nGENERATION='+('a'*32)+'\nREASON=fixture\n')

    def hook(self,child):
        self.observation()
        with patch.dict(os.environ,BALOOT_HOST='khalidWorks'),patch('time.time',side_effect=lambda:self.now),\
                patch.object(remedy.subprocess,'check_output',return_value=self.f.base+'\n'),reservation(self.state,'CHILD') as fd:
            self.assertIsNotNone(fd)
            return remedy.before_packet(self.row,self.a,fd,child,Mock(),load_allowed,plan=self.selected)

    def records(self):
        return [json.loads(p.read_bytes()) for p in (self.state/'plan-remedy-attempts').glob('*.json')]

    def wait_child(self,argv,*unused):
        args=SimpleNamespace(state=self.state,measure_slice='CHILD',
            attempt_binding=argv[argv.index('--attempt-binding')+1],attempt_nonce=argv[argv.index('--attempt-nonce')+1])
        waiting.publish(args,Deferred('capacity',cause='capacity-wait'));return 75

    def test_typed_current_wait_continues_same_transport_attempt_without_spawn_loop(self):
        child=Mock(side_effect=self.wait_child)
        self.assertEqual(self.hook(child),75)
        self.now+=10;self.assertEqual(self.hook(child),0);self.assertEqual(child.call_count,1)
        self.now+=51;self.assertEqual(self.hook(child),75)
        self.assertEqual(child.call_count,2)
        self.assertTrue(all(r['status']=='waiting' and r['attempt']==1 for r in self.records()))
        self.assertNotEqual(child.call_args_list[0].args[0][-1],child.call_args_list[1].args[0][-1])

    def test_rc75_alone_and_wrong_binding_are_failed_transports(self):
        for forged in (False,True):
            with self.subTest(forged=forged):
                def child(argv,*unused):
                    if forged:
                        nonce=argv[argv.index('--attempt-nonce')+1]
                        waiting.publish(SimpleNamespace(state=self.state,measure_slice='CHILD',attempt_binding='f'*64,attempt_nonce=nonce),Deferred('wait'))
                    return 75
                self.assertEqual(self.hook(child),75)
                self.assertTrue(all(r['status']=='failed' for r in self.records()))
                self.now+=181
        self.assertTrue(all(r['attempt']==2 for r in self.records()))

    def test_zero_exit_without_actual_current_verified_record_is_not_completion(self):
        self.assertEqual(self.hook(Mock(return_value=0)),1)
        self.assertTrue(all(r['status']=='failed' for r in self.records()))

    def test_real_child_result_requires_current_full_record_and_preserves_packet_bytes(self):
        packet=self.state/'packet.md';packet.write_bytes(b'partial candidate packet retained\n')
        child=Mock(side_effect=lambda *args:(self.measure(),0)[1])
        self.assertEqual(self.hook(child),0)
        self.assertTrue(all(r['status']=='succeeded' for r in self.records()))
        self.assertEqual(packet.read_bytes(),b'partial candidate packet retained\n')
        self.assertEqual(self.calls,['discover','measure','review-codex','review-claude'])

    def test_current_owner_revocation_during_child_cannot_report_success(self):
        def child(*args):
            self.measure();self.e.seal(later='no');return 0
        self.assertEqual(self.hook(child),1)
        self.assertTrue(all(r['status']=='failed' for r in self.records()))

    def semantic_child(self,argv,*unused):
        from scope_production import producer,refusal
        from scope_production.phases import SemanticRefusal
        from agreement_producer_parts.task_context import measurement_source
        from sup.tests.scope_transaction_fixture import FixtureEffects
        plan=self.plan();provider=self.provider(plan)
        row,_,_,_=measurement_source(provider,'CHILD',self.f.base)
        def negative(agent,stage,request):
            result=self.model(agent,stage,request)
            if stage=='review-codex':result['answer']=dict(outcome='FAIL',findings=['missing detector'],reason='The exact measured scope lacks a required detector')
            return result
        effects=FixtureEffects(provider,negative);effects.allow_new='--reconcile-only' not in argv
        try:producer.produce(plan,row,provider,self.f.base,effects)
        except SemanticRefusal as error:
            args=SimpleNamespace(state=self.state,measure_slice='CHILD',
                attempt_binding=argv[argv.index('--attempt-binding')+1],attempt_nonce=argv[argv.index('--attempt-nonce')+1])
            refusal.publish(args,error);return 2
        raise AssertionError('synthetic review must refuse')

    def test_semantic_child_refusal_survives_model_config_and_tooling_change(self):
        child=Mock(side_effect=self.semantic_child)
        self.assertEqual(self.hook(child),2);self.now+=10000
        self.a.codex_model='different-model'
        with patch('scope_production.generation.current',return_value='f'*64):self.assertEqual(self.hook(child),0)
        self.assertEqual(child.call_count,1)
        self.assertTrue(any(r['status']=='semantic-refusal' for r in self.records()))

    def test_exhaustion_only_dispatches_reconciliation_with_no_fresh_effect_permission(self):
        child=Mock(return_value=1)
        for number in range(1,4):
            self.assertEqual(self.hook(child),1);self.now+=60*number+1
        self.assertEqual(self.hook(child),0)
        self.assertEqual(child.call_count,4)
        self.assertIn('--reconcile-only',child.call_args.args[0])
        self.assertTrue(all(r['attempt']==3 for r in self.records()))

    def test_explicit_routes_catalog_models_and_lock_cross_child_hop(self):
        self.a.scope_config=self.state/'scope-config.json';self.a.scope_config.write_text('{"codex_model":"configured"}')
        self.a.scope_proof_catalog=self.state/'proof-catalog.json'
        self.a.position_command_json='["fixture-only"]';self.a.comment_command_json='["comment-fixture"]'
        # The unit fake transport observes argv only; it cannot invoke a model.
        # Comment routing fixture is injected only in source context; catalog is mandatory.
        from scope_production.configuration import child_options
        opts=child_options(self.a)
        with reservation(self.state,'CHILD') as fd:
            argv,env=remedy.child_command(self.a,'CHILD',self.f.base,opts,fd)
            for key,value in [('plan',self.a.plan),('state',self.state),('repo',self.f.root),('completions',self.a.completions),
                              ('ledger',self.a.ledger),('chain',self.a.chain),('comment-command-json',self.a.comment_command_json),
                              ('reservation-fd',fd),('proof-catalog',self.a.scope_proof_catalog),('codex-model','fake-Codex')]:
                self.assertEqual(argv[argv.index('--'+key)+1],str(value))
            self.assertEqual(env['BALOOT_STATE'],str(self.state));self.assertNotIn('--position-command-json',argv)

    def test_packet_adapters_without_explicit_catalog_never_reach_child(self):
        self.a.position_command_json='["fixture"]';child=Mock()
        self.assertEqual(self.hook(child),1);child.assert_not_called()

    def test_stale_or_future_child_wait_receipt_is_rejected(self):
        args=SimpleNamespace(state=self.state,measure_slice='CHILD',attempt_binding='a'*64,attempt_nonce='b'*32)
        with patch('time.time',return_value=1000):waiting.publish(args,Deferred('wait',next_due=100000))
        record=waiting.consume(self.state,'CHILD','a'*64,'b'*32,999,1000)
        self.assertEqual(record['next_due'],1180)
        for started,now in ((1001,1002),(999,999)):
            with self.assertRaisesRegex(ValueError,'stale or malformed'):waiting.consume(self.state,'CHILD','a'*64,'b'*32,started,now)
