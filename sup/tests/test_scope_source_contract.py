"""Hosted stage-1 source predicates; these never establish full scope approval."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from scope_production import contract as c, context
from sup.tests.scope_contract_fixture import Provider,BASE,SHAPES,example
from sup.tests import test_owner_ledger_chain as owner_fixture
from plan_owner import Owner


class SourceContract(unittest.TestCase):
    def setUp(self):
        from sup.tests.scope_git_test_support import install
        install(self)
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name);self.p=Provider(self.root)

    def test_three_historical_source_shapes_have_exact_complete_source_coverage(self):
        for index in range(3):
            with self.subTest(slice_id=SHAPES[index]['slice_id']):
                plan,row,payload=example(self.p,index);before=copy.deepcopy(plan)
                result=c.verify_payload(plan,row,payload,self.p)
                self.assertEqual(result['original_expected_files'],SHAPES[index]['expected_files'])
                self.assertEqual(result['base'],BASE)
                self.assertNotIn('isolation_proofs',result)
                self.assertEqual(plan,before)
                self.assertFalse((self.p.state/'plan-scopes').exists())

    def test_missing_duplicate_or_reordered_open_coverage_refuses(self):
        plan,row,payload=example(self.p,1)
        for mutation in ('missing','duplicate','entry'):
            altered=copy.deepcopy(payload)
            if mutation=='missing':altered['coverage'].pop()
            elif mutation=='duplicate':altered['coverage'][1]['index']=0
            else:altered['coverage'][0]['entry']='model invented source entry'
            with self.subTest(mutation=mutation),self.assertRaises(ValueError):
                c.verify_payload(plan,row,altered,self.p)

    def test_source_identity_original_paths_and_measured_union_cannot_change(self):
        plan,row,payload=example(self.p)
        for key,value in [('source_sha256','0'*64),('objective','replacement'),('base','not-a-commit'),
                          ('original_expected_files',[]),('new_paths',[]),
                          ('expected_files',payload['expected_files']+['unrequested.txt'])]:
            with self.subTest(field=key),self.assertRaises(ValueError):
                c.verify_payload(plan,row,dict(payload,**{key:value}),self.p)
        self.assertFalse((self.p.state/'plan-scopes').exists())

    def test_quote_hash_and_glob_match_exact_measured_git_source(self):
        plan,row,payload=example(self.p,1)
        for key,value in [('quote','fabricated quotation'),('sha256','0'*64),('path','missing.md')]:
            altered=copy.deepcopy(payload);altered['coverage'][0]['citations'][0][key]=value
            with self.subTest(field=key),self.assertRaises(ValueError):
                c.verify_payload(plan,row,altered,self.p)
        altered=copy.deepcopy(payload);altered['coverage'][0]['paths']=['scripts/other.mjs']
        with self.assertRaisesRegex(ValueError,'glob'):
            c.verify_payload(plan,row,altered,self.p)

    def test_git_source_rejects_nonregular_blob_and_normalized_bytes(self):
        self.p.modes['docs/source.md']='120000'
        with self.assertRaisesRegex(ValueError,'regular blob'):
            c.source(self.p,BASE,'docs/source.md',c.inventory(self.p,BASE))
        self.p.modes.clear();tree=c.inventory(self.p,BASE)
        self.p.files['docs/source.md']=b'changed after tree capture\n'
        with self.assertRaisesRegex(ValueError,'exact Git blob'):
            c.source(self.p,BASE,'docs/source.md',tree)
        with patch.object(c,'MAX_SOURCE_BYTES',4),self.assertRaisesRegex(ValueError,'bounded'):
            c.source(self.p,BASE,'docs/source.md',c.inventory(self.p,BASE))

    def test_original_empty_scope_gets_explicit_objective_measurement_entry(self):
        row=dict(slice_id='EMPTY',kind='PR',objective='Locate exact implementation and tests',expected_files=[])
        self.assertTrue(c.required(row));self.assertEqual(len(c.open_entries(row)),1)
        self.assertIn(row['objective'],c.open_entries(row)[0])
        with self.assertRaises(ValueError):c.open_entries(dict(row,objective=''))
        with self.assertRaises(ValueError):c.open_entries(dict(row,expected_files_open=['']))
        self.assertFalse(c.required(dict(row,kind='CHECK')))

    def owner(self,row,answers):
        fixture=owner_fixture.OwnerChain();fixture.setUp();self.addCleanup(fixture.doCleanups)
        blocks=[]
        for number,(paths,answer) in enumerate(answers):
            question='Approve plan scope for '+row['slice_id']+' EXPECTED_FILES: '+json.dumps(paths)+'?'
            blocks.append(f'- 2026-11-12T00:00:0{number}Z OWNER chat PLAN-SCOPE '+row['slice_id']+
                          ' Question: «'+question+'» Answer verbatim: «'+answer+'»')
        ledger=fixture.ledger+'\n'.join(blocks)+'\n'
        plan=dict(fixture.plan,slices=[row]);rows=owner_fixture.CHAIN.inventory(ledger,plan)
        text=owner_fixture.CHAIN.encode(rows)
        return Owner(plan,lambda:ledger,lambda:text,expected_head=rows[-1][3])

    def test_current_real_owner_scope_binds_payload_and_later_refusal_wins(self):
        plan,row,payload=example(self.p)
        exact=payload['expected_files'];self.p.owner=self.owner(row,[(exact,'yes')])
        constraint=context.owner_constraint(row,self.p)
        self.assertEqual(constraint['expected_files'],exact)
        self.assertTrue(constraint['source'].startswith('ledger:'))
        self.assertEqual(c.sha(constraint['verbatim'].encode()),constraint['sha256'])
        payload['owner_scope']=constraint
        c.verify_payload(plan,row,payload,self.p)
        with self.assertRaisesRegex(ValueError,'current PLAN-SCOPE'):
            c.verify_payload(plan,row,dict(payload,owner_scope=None),self.p)
        self.p.owner=self.owner(row,[(exact,'yes'),(exact,'no')])
        with self.assertRaisesRegex(ValueError,'scope refused'):
            c.verify_payload(plan,row,payload,self.p)

    def test_owner_decision_removing_original_paths_requires_reconciliation(self):
        _,row,_=example(self.p)
        self.p.owner=self.owner(row,[(['scripts/new-only.mjs'],'yes')])
        with self.assertRaisesRegex(ValueError,'removes original exact paths'):
            context.owner_constraint(row,self.p)


if __name__=='__main__':unittest.main()
