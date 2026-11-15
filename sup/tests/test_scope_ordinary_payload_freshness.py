"""Hosted ordinary publication refuses changes after its real final payload check."""
import json
from unittest.mock import patch
from sup.tests.scope_authority_fixture import AuthorityFixture
from sup.tests.scope_transaction_fixture import FixtureEffects
from scope_production import producer,contract
from agreement_producer_parts.task_context import measurement_source


class OrdinaryPayloadFreshness(AuthorityFixture):
    def attempt(self,kind,replacement):
        if kind=='primary':
            self.e.child['notes']='Read tasks:source-context.md before measuring.'
            primary=self.f.root/'source-context.md';primary.write_text('Original approved primary.\n');self.e.seal()
        plan=self.measure();provider=self.provider(plan);path=self.state/'plan-scopes/CHILD.json'
        old=path.read_bytes();record=json.loads(old);base=self.f.base;previous=None
        if replacement:
            base='c'*40;self.bases.add(base);self.f.base=base;previous=contract.sha(old)
            source,_,_,_=measurement_source(provider,'CHILD',base);prepared=[]
            class BeforeInstall(RuntimeError):pass
            def retain_before_install(plan,row,value,view,digest):
                prepared.append(value);raise BeforeInstall('simulated interruption before installation')
            with patch.object(producer,'install',side_effect=retain_before_install),self.assertRaises(BeforeInstall):
                producer.produce(plan,source,provider,base,FixtureEffects(provider,self.model))
            self.assertEqual(len(prepared),1);record=prepared[0];self.assertEqual(path.read_bytes(),old)
        else:path.unlink()
        source,_,_,actual=measurement_source(provider,'CHILD',base)
        self.assertEqual(actual,previous)
        original=producer.verify_payload;verified=[]
        def revoke(*args,**kwargs):
            result=original(*args,**kwargs);verified.append(True)
            if kind=='mini':self.e.seal(later='no')
            elif kind=='root':
                block=self.f.approval.replace('2026-11-11T08:05:41Z','2026-11-13T08:05:41Z').replace('اعتمد الخطة','لا')
                self.e.ledger(self.e.extra+[block])
            else:primary.write_text('Changed after the last real payload verifier.\n')
            return result
        with patch.object(producer,'verify_payload',side_effect=revoke),self.assertRaises(ValueError):
            producer.install(plan,source,record,provider,previous)
        self.assertEqual(verified,[True])
        if replacement:self.assertEqual(path.read_bytes(),old)
        else:self.assertFalse(path.exists())
        self.assertEqual(self.calls,['discover','measure','review-codex','review-claude']*(2 if replacement else 1))
        self.assertEqual(contract.record_artifact(provider,record['proposal'])['base'],base)

    def test_mini_revoked_after_final_payload_leaves_first_install_absent(self):self.attempt('mini',False)
    def test_root_revoked_after_final_payload_leaves_first_install_absent(self):self.attempt('root',False)
    def test_primary_changed_after_final_payload_leaves_first_install_absent(self):self.attempt('primary',False)
    def test_mini_revoked_after_final_payload_preserves_prior_wrapper(self):self.attempt('mini',True)
    def test_root_revoked_after_final_payload_preserves_prior_wrapper(self):self.attempt('root',True)
    def test_primary_changed_after_final_payload_preserves_prior_wrapper(self):self.attempt('primary',True)
