"""Hosted direct completion consumers preserve measured source/Owner authority."""
import copy
import json
import os
from contextlib import ExitStack
from unittest.mock import patch
from sup.tests import test_scope_default_routes as fixture
from sup.tests.scope_authority_fixture import AuthorityFixture
from agreement_producer_parts.source_routes import KEY
from agreement_producer_parts.task_context import verified_row
from plan_evidence import Provider
import plan_completion


class ScopeLiveCompletionRoutes(AuthorityFixture):
    setup_measured=fixture.ScopeDefaultRoutes.setup_measured

    def transport(self):
        def api(provider,path,*args,**kwargs):
            if path=='pulls?state=open&per_page=100':return []
            raise AssertionError('unexpected external transport '+path)
        stack=ExitStack();self.addCleanup(stack.close)
        stack.enter_context(patch.object(Provider,'all_merged',return_value=[]))
        stack.enter_context(patch.object(Provider,'api',api))

    def live(self,**kwargs):
        return plan_completion.live_completion(self.plan_path,self.state,self.f.root,
                                               completions=self.completion_path,**kwargs)

    def assert_consumed(self,engine):
        p=engine.provider;routes=json.loads(p.inputs[KEY])
        self.assertEqual(routes['plan'],str(self.plan_path))
        self.assertEqual(routes['completions'],str(self.completion_path))
        self.assertIn(self.unrelated,engine.slices)
        self.assertEqual(engine.plan,self.selected)
        self.assertEqual(p.inputs[str(self.completion_path)],self.completion_path.read_bytes())
        self.assertTrue(any('/plan-scope-proof-files/' in name for name in p.inputs))
        self.assertEqual(verified_row(p,'CHILD',self.f.base),engine.slices['CHILD'])

    def test_direct_live_completion_custom_sources_consumes_full_measured_authority(self):
        self.setup_measured();self.transport();self.assert_consumed(self.live())

    def test_live_completion_preserves_explicit_owner_routes_and_replays(self):
        self.setup_measured();self.transport();directory=self.f.root/'selected-owner';directory.mkdir()
        for name in ('claude-ledger.md','owner-answers.chain.tsv','owner-answers.chain.tsv.checkpoint.json'):
            (directory/name).write_bytes((self.f.root/name).read_bytes())
        context=dict(plan=self.f.root/'wrong',completions=self.f.root/'wrong-completions',
                     ledger=directory/'claude-ledger.md',chain=directory/'owner-answers.chain.tsv')
        with patch.dict(os.environ,OWNER_CHAIN_CHECKPOINT=str(directory/'owner-answers.chain.tsv.checkpoint.json')):
            engine=self.live(context=context)
        self.assert_consumed(engine)
        routes=json.loads(engine.provider.inputs[KEY]);self.assertEqual(routes['ledger'],str(context['ledger']))
        self.assertEqual(routes['chain'],str(context['chain']))
        replay,_=self.replay(engine.provider)
        import agreement_sources
        with patch.object(agreement_sources,'read_regular',side_effect=AssertionError('live source in Replay')):
            row=verified_row(replay,'CHILD',self.f.base)
        self.assertEqual(row,engine.slices['CHILD'])

    def test_dict_cannot_supply_measured_source_authority_even_with_serialized_routes(self):
        self.setup_measured();self.transport();obj=copy.deepcopy(self.selected)
        obj[KEY]=dict(plan=str(self.plan_path),completions=str(self.completion_path))
        with self.assertRaisesRegex(ValueError,'explicit source plan path'):
            plan_completion.live_completion(obj,self.state,self.f.root,completions=self.completion_path)

    def test_legacy_unmeasured_dict_remains_context_free(self):
        self.transport();obj=dict(slices=[],ext_sources={})
        import agreement_producer_parts.input_context as inputs
        with patch.object(inputs,'bind',side_effect=AssertionError('eager modern provenance')):
            engine=plan_completion.live_completion(obj,self.state,self.f.root,completions=self.f.root/'absent.tsv')
        self.assertEqual(engine.plan,obj);self.assertEqual(engine.records,[])

    def test_direct_live_completion_rejects_revoked_current_owner(self):
        self.setup_measured();self.transport();self.e.seal(later='no')
        self.completion_path.write_bytes((self.f.root/'plan-completions.tsv').read_bytes())
        with self.assertRaises(ValueError):self.live()

    def test_direct_live_completion_refuses_changed_actual_root(self):
        self.setup_measured();self.transport();obj=json.loads(self.plan_path.read_bytes())
        obj['slices'][0]['objective']='Unapproved objective';self.plan_path.write_text(json.dumps(obj))
        with self.assertRaisesRegex(ValueError,'root source differs'):self.live()

    def test_minimal_merge_record_provider_is_bound_before_canonical_consumption(self):
        self.setup_measured();import merge_record,merge_producer
        provider=merge_record.provider(repo=self.f.root,state=self.state)
        result=merge_producer.evidence_context(provider,self.state,self.f.root,self.plan_path)
        self.assertIs(result,provider);self.assertEqual(result.plan,self.selected)
        routes=json.loads(result.inputs[KEY]);self.assertEqual(routes['plan'],str(self.plan_path))
        self.assertEqual(routes['completions'],str(self.f.root/'plan-completions.tsv'))
        self.assertEqual(verified_row(result,'CHILD',self.f.base),next(s for s in self.selected['slices'] if s['slice_id']=='CHILD'))
        self.e.seal(later='no')
        with self.assertRaises(ValueError):verified_row(result,'CHILD',self.f.base)
