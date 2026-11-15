"""Hosted A -> B -> A retry accounting; full-proof recovery still runs first."""
import json
import unittest
from unittest.mock import Mock,patch
from sup.tests.scope_transaction_fixture import TransactionFixture,FixtureEffects,BASE
from scope_production.producer import produce
from scope_production.phases import Deferred,Exhausted,UnknownOutcome


class ScopeGenerationReturn(unittest.TestCase):
    def setUp(self):
        self.f=TransactionFixture();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.failed=Mock(side_effect=OSError('injected infrastructure loss'))
        self.effects=FixtureEffects(self.f.p,self.failed);self.generation_a=self.effects.generation
        self.generation_b='e'*64;self.now=1000

    def run_scope(self):
        with patch('scope_production.phases.time.time',return_value=self.now):
            return produce(self.f.plan,self.f.row,self.f.p,BASE,self.effects)

    def rows(self):
        path=next((self.f.root/'plan-scope-measurements').rglob('discover-attempts.json'))
        return json.loads(path.read_bytes())['attempts']

    def exhaust_a(self):
        for number in range(1,4):
            with self.assertRaises(UnknownOutcome):self.run_scope()
            self.now+=60*number+1
        with self.assertRaises(Exhausted):self.run_scope()

    def test_return_to_exhausted_generation_never_launches_a_fourth_effect(self):
        self.exhaust_a();self.effects.generation=self.generation_b
        with self.assertRaises(UnknownOutcome):self.run_scope()
        self.effects.generation=self.generation_a;self.now+=10000
        for _ in range(2):
            with self.assertRaises(Exhausted):self.run_scope()
        self.assertEqual(self.failed.call_count,4)
        self.assertEqual([(r['generation'],r['attempt']) for r in self.rows()],
                         [(self.generation_a,1),(self.generation_a,2),(self.generation_a,3),(self.generation_b,1)])

    def test_return_uses_its_own_prior_finish_and_attempt_backoff(self):
        with self.assertRaises(UnknownOutcome):self.run_scope()
        self.now=1010;self.effects.generation=self.generation_b
        with self.assertRaises(UnknownOutcome):self.run_scope()
        self.now=1020;self.effects.generation=self.generation_a
        with self.assertRaises(Deferred) as caught:self.run_scope()
        self.assertEqual(caught.exception.next_due,1060)
        self.now=1061
        with self.assertRaises(UnknownOutcome):self.run_scope()
        self.assertEqual([r['attempt'] for r in self.rows()],[1,1,2])
        self.assertEqual(self.failed.call_count,3)

    def test_repeated_interleaving_preserves_each_generation_budget(self):
        expected=[]
        for number in range(1,4):
            for generation in (self.generation_a,self.generation_b):
                self.effects.generation=generation
                with self.assertRaises(UnknownOutcome):self.run_scope()
                expected.append((generation,number));self.now+=1000
        for generation in (self.generation_a,self.generation_b):
            self.effects.generation=generation
            with self.assertRaises(Exhausted):self.run_scope()
        self.assertEqual([(r['generation'],r['attempt']) for r in self.rows()],expected)
        self.assertEqual(self.failed.call_count,6)

    def test_complete_latest_proof_recovers_before_returned_generation_exhaustion(self):
        self.exhaust_a();self.effects.generation=self.generation_b
        self.effects.callback=self.f.model;execute=self.effects.execute
        def crash_after_proof(raw,fd):
            execute(raw,fd)
            raise OSError('lost response after complete proof')
        with patch.object(self.effects,'execute',side_effect=crash_after_proof),self.assertRaises(UnknownOutcome):
            self.run_scope()
        self.effects.generation=self.generation_a;self.effects.allow_new=False
        with self.assertRaisesRegex(Deferred,'no new model invocation'):self.run_scope()
        rows=self.rows();self.assertEqual(rows[-1]['status'],'confirmed')
        self.assertEqual(rows[-1]['generation'],self.generation_b)
        self.assertEqual(rows[-1]['attempt'],1)
        self.assertEqual([stage for _,stage,_ in self.f.calls],['discover'])
        self.assertEqual(self.failed.call_count,3)


if __name__=='__main__':unittest.main()
