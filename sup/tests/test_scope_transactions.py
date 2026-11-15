"""Hosted durable scope transactions; no CLI/remedy activation or live models."""
import copy
import json
from pathlib import Path
import unittest
from unittest.mock import Mock,patch
from sup.tests.scope_transaction_fixture import TransactionFixture,FixtureEffects,BASE
from scope_production.producer import produce as real_produce,retain
from scope_production import contract,proofs
from scope_production.phases import Deferred,Exhausted,UnknownOutcome
from scope_production.adapters import NotStarted,Models


class ScopeTransactions(unittest.TestCase):
    def setUp(self):
        self.f=TransactionFixture();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.now=1000
        self.effects=FixtureEffects(self.f.p,self.f.model)


    def run_scope(self,effects=None):
        with patch('scope_production.phases.time.time',return_value=self.now):
            return real_produce(self.f.plan,self.f.row,self.f.p,BASE,effects or self.effects)


    def test_crash_after_complete_proof_recovers_before_budget_or_second_call(self):
        execute=self.effects.execute
        def crash(raw,fd):
            result=execute(raw,fd)
            if json.loads(raw)['stage']=='discover':raise OSError('crash after durable full receipt')
            return result
        with patch.object(self.effects,'execute',side_effect=crash),self.assertRaises(UnknownOutcome):self.run_scope()
        self.assertEqual([stage for _,stage,_ in self.f.calls],['discover'])
        self.run_scope()  # no clock advance; recovery precedes backoff
        self.assertEqual([stage for _,stage,_ in self.f.calls],['discover','measure','review-codex','review-claude'])


    def test_crash_after_reservation_is_unknown_then_bounded_not_manual_tombstone(self):
        with patch.object(self.effects,'prerequisites',side_effect=KeyboardInterrupt),self.assertRaises(KeyboardInterrupt):self.run_scope()
        self.assertEqual(self.f.calls,[])
        with self.assertRaises(Deferred):self.run_scope()
        self.assertEqual(self.f.calls,[])
        self.now+=61;self.run_scope()
        ledger=json.loads(next((self.f.root/'plan-scope-measurements').rglob('discover-attempts.json')).read_bytes())
        self.assertEqual([row['status'] for row in ledger['attempts']],['unknown','confirmed'])
        self.assertNotEqual(ledger['attempts'][0]['envelope']['nonce'],ledger['attempts'][1]['envelope']['nonce'])


    def test_confirmed_not_started_has_same_backoff_budget_and_no_model(self):
        with patch.object(self.effects,'prerequisites',side_effect=NotStarted('prerequisite missing')):
            for number in range(1,4):
                with self.assertRaises(NotStarted):self.run_scope()
                with self.assertRaises(Deferred if number<3 else Exhausted):self.run_scope()
                self.now+=60*number+1
            with self.assertRaises(Exhausted):self.run_scope()
        self.assertEqual(self.f.calls,[])
        rows=json.loads(next((self.f.root/'plan-scope-measurements').rglob('discover-attempts.json')).read_bytes())['attempts']
        self.assertEqual([r['status'] for r in rows],['not-started']*3)


    def test_unknown_effect_failure_reconciles_then_counts_each_attempt(self):
        call=Mock(side_effect=OSError('no complete receipt'))
        effects=FixtureEffects(self.f.p,call)
        for number in range(1,4):
            with self.assertRaises(UnknownOutcome):self.run_scope(effects)
            self.now+=60*number+1
        with self.assertRaises(Exhausted):self.run_scope(effects)
        self.assertEqual(call.call_count,3)
        rows=json.loads(next((self.f.root/'plan-scope-measurements').rglob('discover-attempts.json')).read_bytes())['attempts']
        self.assertEqual(len({r['envelope']['nonce'] for r in rows}),3)


    def test_semantic_review_fail_is_retained_and_not_retried_until_pass(self):
        def reject(agent,stage,subject):
            result=self.f.model(agent,stage,subject)
            if stage=='review-codex':result['answer']=dict(outcome='FAIL',findings=['missing detector coverage'],reason='Source requires detector proof')
            return result
        effects=FixtureEffects(self.f.p,reject)
        for _ in range(2):
            with self.assertRaisesRegex(ValueError,'semantic review refusal retained'):self.run_scope(effects)
            self.now+=10000;effects.generation='e'*64
        self.assertEqual([stage for _,stage,_ in self.f.calls],['discover','measure','review-codex'])
        self.assertFalse((self.f.root/'plan-scopes').exists())
        artifacts=[json.loads(p.read_bytes()) for p in (self.f.root/'plan-scope-artifacts').glob('*.json')]
        self.assertTrue(any(v.get('kind')=='SCOPE_MEASUREMENT_REVIEW' and v.get('findings')==['missing detector coverage'] for v in artifacts))


    def test_catalog_requires_full_proof_and_never_falls_back(self):
        self.run_scope();record=self.f.record();payload=contract.record_artifact(self.f.p,record['proposal'])
        reviews=[contract.record_artifact(self.f.p,r) for r in record['reviews']]
        refs=[payload['discovery_proof'],payload['measurement_proof'],*[r['proof'] for r in reviews]]
        catalog=self.f.root/'catalog.json';catalog.write_text(json.dumps(dict(version=1,kind='SCOPE_PROOF_CATALOG',proofs=refs)))
        model=Models(state=self.f.root,provider=self.f.p,codex_model='fake-Codex',claude_model='fake-Claude',proof_catalog=catalog)
        first=proofs.consume(self.f.p,refs[0]);request=first['envelope']['request']
        with patch('isolate_parts.scope_runner.invoke',side_effect=AssertionError('replay cannot call a model')) as invoke:
            raw=model.prepare('Codex','discover',request);reply=model.execute(raw,None)
            self.assertEqual(reply['proof'],refs[0])
            model.models['Codex']='different-configured-model'
            with self.assertRaisesRegex(ValueError,'no unique exact phase proof'):
                model.prepare('Codex','discover',request)
            invoke.assert_not_called()
        catalog.write_text(json.dumps(dict(version=1,kind='SCOPE_PROOF_CATALOG',proofs=[dict(evidence_url='scope-artifact:'+'0'*64,evidence_sha256='0'*64)]*4)))
        with self.assertRaises((OSError,ValueError)):Models(state=self.f.root,provider=self.f.p,proof_catalog=catalog)


    def test_repaired_generation_gets_bounded_infrastructure_budget_without_erasing_history(self):
        effects=FixtureEffects(self.f.p,Mock(side_effect=OSError('old generation prerequisite')))
        for number in range(1,4):
            with self.assertRaises(UnknownOutcome):self.run_scope(effects)
            self.now+=60*number+1
        with self.assertRaises(Exhausted):self.run_scope(effects)
        repaired=FixtureEffects(self.f.p,self.f.model);repaired.generation='e'*64
        self.run_scope(repaired)
        rows=json.loads(next((self.f.root/'plan-scope-measurements').rglob('discover-attempts.json')).read_bytes())['attempts']
        self.assertEqual([r['attempt'] for r in rows],[1,2,3,1])
        self.assertEqual(rows[-1]['generation'],'e'*64)


    def test_pressure_after_confirmed_phase_waits_without_repeating_success(self):
        prepare=self.effects.prepare
        def hold(agent,stage,subject):
            if stage=='measure':raise Deferred('load changed',cause='capacity-wait')
            return prepare(agent,stage,subject)
        with patch.object(self.effects,'prepare',side_effect=hold),self.assertRaises(Deferred):self.run_scope()
        self.assertEqual([stage for _,stage,_ in self.f.calls],['discover'])
        self.run_scope()
        self.assertEqual([stage for _,stage,_ in self.f.calls],['discover','measure','review-codex','review-claude'])


    def test_phase_backoff_due_uses_phase_finish_after_outer_start(self):
        with patch.object(self.effects,'execute',side_effect=OSError('transport')),self.assertRaises(UnknownOutcome):self.run_scope()
        self.now+=10
        with self.assertRaises(Deferred) as caught:self.run_scope()
        self.assertEqual(caught.exception.next_due,1060)


    def test_valid_resume_reuses_confirmed_phases_and_leaves_original_plan_unchanged(self):
        before=copy.deepcopy(self.f.plan)
        first=self.run_scope();self.assertEqual(first['status'],'installed')
        self.assertEqual(len(self.f.calls),4)
        second=self.run_scope();self.assertEqual(second['status'],'installed')
        self.assertEqual(first['evidence_sha256'],second['evidence_sha256'])
        self.assertEqual(self.f.plan,before);self.assertEqual(len(self.f.calls),4)
        self.assertFalse((self.f.root/'plan-packets').exists())

    def test_reconciliation_only_recovers_exact_proof_but_cannot_start_next_phase(self):
        execute=self.effects.execute
        def crash(raw,fd):
            result=execute(raw,fd)
            raise OSError('receipt durable before response')
        with patch.object(self.effects,'execute',side_effect=crash),self.assertRaises(UnknownOutcome):self.run_scope()
        self.effects.allow_new=False
        with self.assertRaisesRegex(Deferred,'no new model invocation'):self.run_scope()
        self.assertEqual([stage for _,stage,_ in self.f.calls],['discover'])
        path=next((self.f.root/'plan-scope-measurements').rglob('discover-attempts.json'))
        self.assertEqual(json.loads(path.read_text())['attempts'][0]['status'],'confirmed')
        self.assertFalse(list(path.parent.glob('measure-attempts.json')))
