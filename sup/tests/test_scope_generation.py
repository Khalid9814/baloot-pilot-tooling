"""Hosted code-generation fixtures: source identity is not runtime qualification."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch
from sup.tests import test_scope_transactions as transactions
from sup.tests.scope_transaction_fixture import FixtureEffects
from scope_production import generation
from scope_production.phases import UnknownOutcome,Exhausted


class ScopeSourceGeneration(unittest.TestCase):
    run_scope=transactions.ScopeTransactions.run_scope
    def setUp(self):
        transactions.ScopeTransactions.setUp(self)
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.code=Path(temp.name)
        for name in ('plan_scope.py','plan_records.py','agreement_sources.py',
                     'scope_production/__init__.py','scope_production/generation.py',
                     'agreement_producer_parts/__init__.py','agreement_producer_parts/source_routes.py'):
            path=self.code/'sup'/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('# qualified source fixture\n')
        self.selected=patch.object(generation,'__file__',str(self.code/'sup/scope_production/generation.py'))
        self.selected.start();self.addCleanup(self.selected.stop)

    def test_source_closure_includes_helpers_and_packages_but_not_tests_or_state(self):
        old=generation.current()
        for name in ('sup/plan_scope.py','sup/plan_records.py','sup/agreement_sources.py',
                     'sup/agreement_producer_parts/source_routes.py'):
            path=self.code/name;prior=path.read_bytes();path.write_bytes(prior+b'# repaired\n')
            self.assertNotEqual(generation.current(),old,name);path.write_bytes(prior)
        for name in ('sup/tests/test_scope.py','baloot-state/private.py'):
            path=self.code/name;path.parent.mkdir(exist_ok=True);path.write_text('excluded')
        self.assertEqual(generation.current(),old)
        (self.code/'sup/plan_scope.py').unlink()
        (self.code/'sup/plan_scope.py').symlink_to(self.code/'sup/plan_records.py')
        with self.assertRaisesRegex(ValueError,'symlinked'):generation.current()

    def test_actual_helper_repair_resets_only_bounded_infrastructure_budget(self):
        effects=FixtureEffects(self.f.p,Mock(side_effect=OSError('broken helper')))
        old=effects.generation
        for number in range(1,4):
            with self.assertRaises(UnknownOutcome):self.run_scope(effects)
            self.now+=60*number+1
        with self.assertRaises(Exhausted):self.run_scope(effects)
        (self.code/'sup/agreement_sources.py').write_text('# repaired qualified fixture helper\n')
        repaired=FixtureEffects(self.f.p,self.f.model)
        self.assertNotEqual(repaired.generation,old);self.run_scope(repaired)
        rows=json.loads(next((self.f.root/'plan-scope-measurements').rglob('discover-attempts.json')).read_bytes())['attempts']
        self.assertEqual([r['attempt'] for r in rows],[1,2,3,1])
        self.assertEqual([r['generation'] for r in rows],[old,old,old,repaired.generation])

    def test_helper_repair_never_retries_confirmed_semantic_refusal(self):
        def reject(agent,stage,subject):
            result=self.f.model(agent,stage,subject)
            if stage=='review-codex':result['answer']=dict(outcome='FAIL',findings=['source gap'],reason='Exact source coverage incomplete')
            return result
        effects=FixtureEffects(self.f.p,reject)
        with self.assertRaisesRegex(ValueError,'semantic review refusal retained'):self.run_scope(effects)
        (self.code/'sup/plan_records.py').write_text('# repaired qualified fixture helper\n')
        repaired=FixtureEffects(self.f.p,self.f.model)
        self.assertNotEqual(repaired.generation,effects.generation)
        with self.assertRaisesRegex(ValueError,'semantic review refusal retained'):self.run_scope(repaired)
        self.assertEqual([stage for _,stage,_ in self.f.calls],['discover','measure','review-codex'])
        self.assertFalse((self.f.root/'plan-scopes').exists())
