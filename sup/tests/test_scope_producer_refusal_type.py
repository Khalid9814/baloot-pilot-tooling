"""Stage4 only full confirmed negative reviews establish the code-owned refusal type."""
from sup.tests import scope_authority_fixture as fixture
from sup.tests.scope_transaction_fixture import FixtureEffects
from agreement_producer_parts.task_context import measurement_source
from scope_production import producer,contract,proof_policy
from scope_production.phases import SemanticRefusal


class ScopeProducerRefusalType(fixture.AuthorityFixture):
    def effects(self,malformed=False):
        plan=self.plan();provider=self.provider(plan)
        row,_,_,_=measurement_source(provider,'CHILD',self.f.base)
        def negative(agent,stage,subject):
            value=self.model(agent,stage,subject)
            if stage=='review-codex':value['answer']=dict(outcome='UNKNOWN' if malformed else 'FAIL',findings=['missing detector'],reason='Exact scope lacks a required detector')
            return value
        return plan,row,provider,FixtureEffects(provider,negative)

    def test_confirmed_negative_review_has_retained_full_proof_and_is_never_resampled(self):
        plan,row,provider,effects=self.effects()
        with self.assertRaises(SemanticRefusal) as caught:producer.produce(plan,row,provider,self.f.base,effects)
        reference=caught.exception.review;review=contract.record_artifact(provider,reference)
        proof_policy.refusal(plan,row,review,provider,self.f.base)
        calls=list(self.calls);self.assertEqual(calls,['discover','measure','review-codex'])
        effects.generation='different-code-generation'
        with self.assertRaises(SemanticRefusal):producer.produce(plan,row,provider,self.f.base,effects)
        self.assertEqual(self.calls,calls)
        effects.models['Codex']='different-model'
        with self.assertRaises(ValueError):producer.produce(plan,row,provider,self.f.base,effects)
        self.assertEqual(self.calls,calls);self.assertFalse((self.state/'plan-scopes/CHILD.json').exists())

    def test_malformed_confirmed_output_is_not_dispute_or_permission_for_new_calls(self):
        plan,row,provider,effects=self.effects(malformed=True)
        for generation in ('first','changed'):
            effects.generation=generation
            with self.assertRaises(ValueError) as caught:producer.produce(plan,row,provider,self.f.base,effects)
            self.assertNotIsInstance(caught.exception,SemanticRefusal)
            self.assertEqual(self.calls,['discover','measure','review-codex'])
        self.assertFalse((self.state/'plan-scopes/CHILD.json').exists())
