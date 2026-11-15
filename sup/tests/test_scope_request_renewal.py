"""Actual chooser/remedy no-fallthrough and verified old-base renewal cases."""
import copy
import json
from types import SimpleNamespace
from unittest.mock import Mock,patch
from sup.tests.scope_authority_fixture import AuthorityFixture
from sup.tests.test_plan_enforcement import PN
from agreement_producer_parts.input_context import options
import plan_remedy as R


class ScopeRequestRenewal(AuthorityFixture):
    def arguments(self):
        return SimpleNamespace(root=self.state,state=self.state,repo=self.f.root,base=self.f.base,
            plan=self.f.root/'master-plan-v53.json',completions=self.f.root/'plan-completions.tsv',
            ledger=self.f.root/'claude-ledger.md',chain=self.f.root/'owner-answers.chain.tsv',
            config=None,scope_config=None,scope_proof_catalog=None,codex_model='fake-Codex',claude_model='fake-Claude')

    def choose(self):
        plan=self.plan();p=self.provider(plan)
        env=PN.Env(self.state,[],[],lambda n:False,lambda b:0,lambda p:'unused',lambda *a:(0,''))
        env.completion=self.engine(plan,p)
        return PN.evaluate(plan,[],env)

    def request(self,report):
        return next(r for r in report['packet_requests'] if r['slice_id']=='CHILD')

    def test_old_typed_request_after_current_valid_install_reruns_chooser_without_packet_work(self):
        report=self.choose();self.assertEqual(self.request(report)['request'],'SCOPE_MEASUREMENT')
        path=self.state/'plan-packets/CHILD.md';path.parent.mkdir();path.write_bytes(b'unchanged partial candidate\n')
        self.measure()
        with patch.dict('os.environ',BALOOT_HOST='khalidWorks'),patch.object(R,'run_child') as child,\
                patch('isolate_parts.scope_runner.invoke') as model:
            self.assertEqual(R.tick(report,self.arguments()),0)
        child.assert_not_called();model.assert_not_called()
        self.assertEqual(path.read_bytes(),b'unchanged partial candidate\n')
        self.assertNotEqual(self.request(self.choose())['request'],'SCOPE_MEASUREMENT')
        self.assertEqual(self.calls,['discover','measure','review-codex','review-claude'])

    def test_fully_verified_old_measurement_requests_explicit_new_base_renewal(self):
        self.measure();self.f.base='c'*40;self.bases.add(self.f.base)
        request=self.request(self.choose())
        self.assertEqual(request['request'],'SCOPE_MEASUREMENT');self.assertEqual(request['base'],self.f.base)
        self.assertEqual(self.calls,['discover','measure','review-codex','review-claude'])
        # Renewal cannot erase a tampered old record to get a fresh budget.
        record=json.loads((self.state/'plan-scopes/CHILD.json').read_bytes())
        path=self.state/'plan-scope-artifacts'/(record['proposal']['evidence_sha256']+'.json')
        path.write_bytes(path.read_bytes()+b' ')
        self.assertFalse(any(r['request']=='SCOPE_MEASUREMENT' for r in self.choose()['packet_requests']))

    def test_refused_typed_request_does_not_fall_through_to_an_agreement_child(self):
        report=self.choose();self.e.seal(scope=['docs/original.md'],scope_answer='no')
        path=self.state/'plan-packets/CHILD.md';path.parent.mkdir();path.write_bytes(b'unchanged candidate')
        with patch.dict('os.environ',BALOOT_HOST='khalidWorks'),patch.object(R,'run_child') as child:
            self.assertEqual(R.tick(report,self.arguments()),0)
        child.assert_not_called();self.assertEqual(path.read_bytes(),b'unchanged candidate')
