"""Hosted context-free callers retain exact source routes for measured overlays."""
import importlib.util
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from sup.tests.scope_authority_fixture import AuthorityFixture
from agreement_producer_parts import input_context
from agreement_producer_parts.source_routes import KEY
from plan_evidence import Provider
from plan_overlays import load_effective
import agreement_sources


class ScopeDefaultRoutes(AuthorityFixture):
    def setup_measured(self):
        plan=self.measure();self.selected=plan
        self.plan_path=self.f.root/'selected-original.json';self.plan_path.write_bytes(self.f.raw)
        self.completion_path=self.f.root/'selected-completions.tsv'
        self.completion_path.write_bytes((self.f.root/'plan-completions.tsv').read_bytes())
        self.unrelated=next(row for row in plan['slices'] if row['slice_id']!='CHILD')['slice_id']
        env=patch.dict(os.environ,PILOT_EVIDENCE_TASKS=str(self.f.root))
        env.start();self.addCleanup(env.stop)

    def capture(self,context=None):
        instances=[];original=input_context.bind
        def bind(*args,**kwargs):
            result=original(*args,**kwargs);instances.append(result);return result
        with patch.object(input_context,'bind',side_effect=bind):
            result=load_effective(self.plan_path,self.state,self.f.root,self.completion_path,context=context)
        self.assertEqual(len(instances),1)
        return result,instances[0]

    def test_context_free_custom_paths_capture_actual_routes_and_unrelated_slice(self):
        self.setup_measured();result,p=self.capture();routes=json.loads(p.inputs[KEY])
        self.assertEqual(result,self.selected)
        self.assertEqual(routes['plan'],str(self.plan_path));self.assertEqual(routes['completions'],str(self.completion_path))
        self.assertEqual(routes['tasks'],str(self.f.root));self.assertEqual(routes['ledger'],str(self.f.root/'claude-ledger.md'))
        self.assertEqual(p.inputs[str(self.completion_path)],self.completion_path.read_bytes())
        self.assertEqual(next(s for s in result['slices'] if s['slice_id']==self.unrelated),next(s for s in self.selected['slices'] if s['slice_id']==self.unrelated))
        self.assertIn('scope_measurement',next(s for s in result['slices'] if s['slice_id']=='CHILD'))

    def test_actual_paths_override_context_defaults_but_preserve_selected_owner(self):
        self.setup_measured()
        directory=self.f.root/'selected-owner';directory.mkdir()
        for name in ('claude-ledger.md','owner-answers.chain.tsv','owner-answers.chain.tsv.checkpoint.json'):
            (directory/name).write_bytes((self.f.root/name).read_bytes())
        selected=dict(plan=self.f.root/'wrong-plan',completions=self.f.root/'wrong-completions',
                      ledger=directory/'claude-ledger.md',chain=directory/'owner-answers.chain.tsv')
        with patch.dict(os.environ,OWNER_CHAIN_CHECKPOINT=str(directory/'owner-answers.chain.tsv.checkpoint.json')):
            result,p=self.capture(selected)
        routes=json.loads(p.inputs[KEY])
        self.assertEqual(result,self.selected);self.assertEqual(routes['plan'],str(self.plan_path))
        self.assertEqual(routes['completions'],str(self.completion_path))
        self.assertEqual(routes['ledger'],str(selected['ledger']));self.assertEqual(routes['chain'],str(selected['chain']))
        self.assertEqual(routes['checkpoint'],str(directory/'owner-answers.chain.tsv.checkpoint.json'))

    def test_context_free_binding_replays_with_no_live_source_fallback(self):
        self.setup_measured();result,p=self.capture()
        replay,_=self.replay(p)
        from agreement_producer_parts.generated_lineage import root_plan
        with patch.object(agreement_sources,'read_regular',side_effect=AssertionError('live source during Replay')):
            root=root_plan(replay)
        self.assertEqual(root['_source_sha256'],result['_source_sha256'])

    def test_revoked_default_owner_cannot_borrow_valid_retained_measurement(self):
        self.setup_measured();self.e.seal(later='no')
        self.completion_path.write_bytes((self.f.root/'plan-completions.tsv').read_bytes())
        with self.assertRaises(ValueError):self.capture()

    def test_custom_plan_bytes_cannot_replace_pinned_original(self):
        self.setup_measured();data=json.loads(self.plan_path.read_bytes());data['slices'][0]['title']='Unapproved source'
        self.plan_path.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError,'root source differs'):self.capture()

    def test_legacy_unmeasured_context_free_load_does_not_eagerly_require_routes(self):
        path=self.f.root/'legacy.json';path.write_text(json.dumps(dict(version='v5',slices=[dict(slice_id='OLD',order=1,kind='PR',objective='Existing legacy fixture')],ext_sources={})))
        completions=self.f.root/'absent-legacy-completions.tsv'
        with patch.object(input_context,'bind',side_effect=AssertionError('eager modern source binding')):
            result=load_effective(path,self.state,self.f.root,completions)
        self.assertEqual(result['slices'][0]['slice_id'],'OLD')
        self.assertFalse(completions.exists())

    def test_actual_ensure_token_cli_handles_unrelated_slice_with_measured_sibling(self):
        self.setup_measured();title=self.f.root/'title';body=self.f.root/'body'
        title.write_text('Review ('+self.unrelated+')');body.write_text('Authored prose retained.\n')
        path=Path(__file__).resolve().parents[1]/'ensure-plan-token.py'
        spec=importlib.util.spec_from_file_location('scope_ensure_token_fixture',path)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        argv=[str(path),self.unrelated,str(title),str(body),'--plan',str(self.plan_path),'--state',str(self.state),
              '--repo',str(self.f.root),'--completions',str(self.completion_path)]
        with patch('sys.argv',argv):module.main()
        self.assertEqual(body.read_text(),'TASK_CODE: ('+self.unrelated+')\n\nAuthored prose retained.\n')
        self.assertEqual(title.read_text(),'Review ('+self.unrelated+')')

    def test_actual_task_custody_call_loads_scope_before_its_downstream_authority_gate(self):
        self.setup_measured();(self.f.root/'master-plan.json').write_bytes(self.f.raw)
        import task_custody,agreement_producer
        calls=[]
        class ReachedAuthorityGate(RuntimeError):pass
        def gate(plan,receipt):
            calls.append(plan);self.assertEqual(plan,self.selected)
            self.assertIn(self.unrelated,{s['slice_id'] for s in plan['slices']})
            raise ReachedAuthorityGate('stop before unrelated custody writers')
        # Only the next consumer is stopped; load_effective, Provider and scope
        # source/Owner/full-proof verification are all real.
        with patch.object(agreement_producer,'chooser',return_value=SimpleNamespace(executable_problems=gate)),self.assertRaises(ReachedAuthorityGate):
            task_custody.initial_authority(self.state,self.f.root,dict(task_code=self.unrelated))
        self.assertEqual(len(calls),1)

    def test_actual_integration_scope_call_loads_measured_plan_for_unrelated_packet(self):
        self.setup_measured();import integration_scope,plan_agreement
        packet=self.state/'plan-packets'/(self.unrelated+'.md');packet.parent.mkdir(exist_ok=True);packet.write_bytes(b'Exact retained packet bytes\n')
        digest=__import__('hashlib').sha256(packet.read_bytes()).hexdigest();agreements=self.state/'agreements';directory=agreements/self.unrelated;directory.mkdir(parents=True)
        for name,value in [('agreement.md',dict(slice_id=self.unrelated,packet_sha256=digest)),('inputs.md',dict(base=self.f.base)),('comparison.md',dict(debate_sha256='a'*64))]:
            (directory/name).write_text('```json\n'+json.dumps(value)+'\n```\n')
        observed=[]
        class ReachedAgreementGate(RuntimeError):pass
        def gate(p,intent,actual,base):
            observed.append(intent);self.assertEqual(p.plan,self.selected)
            self.assertEqual(intent['slice_id'],self.unrelated);self.assertEqual(actual,packet);self.assertEqual(base,self.f.base)
            raise ReachedAgreementGate('stop before unrelated packet agreement verification')
        with patch.dict(os.environ,PILOT_PLAN=str(self.plan_path)),patch.object(Provider,'pr',return_value=dict(body='TASK_CODE: '+self.unrelated,title='')),\
                patch.object(Provider,'agreement_directory',return_value=agreements),patch.object(Provider,'queue_inventory',return_value=[]),\
                patch.object(plan_agreement,'check',side_effect=gate),self.assertRaises(ReachedAgreementGate):
            integration_scope.scope(self.state,self.f.root,7)
        self.assertEqual(len(observed),1);self.assertEqual(packet.read_bytes(),b'Exact retained packet bytes\n')
