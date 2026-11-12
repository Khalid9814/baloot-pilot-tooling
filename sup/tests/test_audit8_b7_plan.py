"""Batch 7: split authorization and owner decisions, entirely offline."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from plan_evidence import Provider
from plan_owner import Owner, other_branch
from plan_completion import Completion
from plan_records import sha
from sup.tests import test_owner_ledger_chain as fixture_chain
from sup.tests.test_enforce_0c import rec

class SplitConstraints(unittest.TestCase):
    def test_F171_every_child_preserves_parent_authorization(self):
        parent=dict(slice_id='P',kind='PR',order=1,objective='same',expected_files=['a','b'],
                    depends_on=['OWN'],dependency_kinds={'OWN':'DONE'},owner_gate_item='OWN',
                    conditional_on='CHOICE',conditional_on_also=['SECOND'],lock_files=['shared'],
                    freeze='release',risk='HIGH')
        with tempfile.TemporaryDirectory() as d:
            p=Provider.__new__(Provider);p.plan={'slices':[parent]};p.state=Path(d);p.inputs={}
            (p.state/'plan-splits').mkdir()
            children=[dict(copy.deepcopy(parent),slice_id='A',order=1.001,expected_files=['a']),
                      dict(copy.deepcopy(parent),slice_id='B',order=1.002,expected_files=['b'])]
            def check(value):
                receipt=dict(kind='PURE_SPLIT',author={'role':'supervisor'},parent='P',objective='same',children=value,
                             assents=[dict(agent=a,assent='AGREE') for a in ['Claude','Codex']])
                raw=json.dumps(receipt).encode();p.read=lambda _:raw
                proposal=dict(parent='P',objective='same',children=value,supervisor_receipt={
                    'url':'https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-1','sha256':sha(raw)})
                (p.state/'plan-splits/A.json').write_text(json.dumps(proposal))
                return p.pure_split(value[0])
            self.assertTrue(check(children))
            for key in ['depends_on','dependency_kinds','owner_gate_item','conditional_on','conditional_on_also','lock_files','freeze','risk','kind']:
                with self.subTest(key=key):
                    bad=copy.deepcopy(children);bad[1].pop(key)
                    self.assertFalse(check(bad))
            bad=copy.deepcopy(children);bad[1]['split_children']=['ALREADY-DONE']
            self.assertFalse(check(bad))
            bad=copy.deepcopy(children);bad[1]['generated_by']='OTHER'
            self.assertFalse(check(bad))

class OwnerBindings(unittest.TestCase):
    def owner(self, block, slices=()):
        f=fixture_chain.OwnerChain();f.setUp()
        ledger=f.ledger+'- 2026-11-12T00:00:00Z OWNER chat '+block+'\n'
        chain=fixture_chain.CHAIN.encode(fixture_chain.CHAIN.inventory(ledger,f.plan))
        return Owner(dict(f.plan,slices=list(slices)),lambda:ledger,lambda:chain,expected_head=fixture_chain.CHAIN.decode(chain)[-1][3])
    def row(self):return {'evidence_url':'ledger:2026-11-12T00:00:00Z'}
    def test_F139_bulk_answers_and_unrelated_header_are_refused(self):
        for block in ['S1 S2 Question: «S1 approve?» Answer verbatim: «yes» Question: «S2 approve?» Answer verbatim: «no»',
                      'S2 Question: «Coffee?» Answer verbatim: «yes»',
                      'S2 Question: «S2 approve?» Answer verbatim: «yes» unresolved second decision']:
            with self.subTest(block=block),self.assertRaises(ValueError):self.owner(block).approved('S2',self.row())
        self.assertEqual(self.owner('S2 Question: «S2 approve?» Answer verbatim: «yes»').approved('S2',self.row())['answer'],'yes')
    def test_F139_exact_adopted_question_supports_header_item(self):
        item=dict(slice_id='S2',question_en='Ship this scoped change?')
        self.assertEqual(self.owner('S2 Question: «Ship this scoped change?» Answer verbatim: «yes»',[item]).approved('S2',self.row())['answer'],'yes')
    def test_F156_arabic_answers_close_controlling_decision(self):
        for sid,answer,canonical,target in [
            ('OWN-BETA-ENV','ستيجنق','staging','OWN-BETA-PROD-SETUP'),
            ('OWN-BETA-ENV','الإنتاج','production','OWN-PROD-DATA'),
            ('OWN-BETA-ENV','الانتاج','production','OWN-PROD-DATA'),
            ('OWN-SANDBOX-POLICY','بدون تصفير','no reset','OWN-BETA-SANDBOX-RESET')]:
            with self.subTest(answer=answer):
                item=dict(slice_id=sid,kind='OWNER')
                p=Provider.__new__(Provider);p.merged=[];p.plan={'slices':[item]}
                p.owner=self.owner(f'{sid} Question: «{sid} choose?» Answer verbatim: «{answer}»')
                row=dict(rec(sid,kind='OWNER'),**self.row());row['evidence_sha256']=sha(p.owner.block(row['evidence_url']).encode())
                e=Completion(p.plan,[row],p)
                self.assertTrue(e.done(sid),e.problems)
                self.assertEqual(e.answer(sid)['answer'],canonical)
                self.assertTrue(other_branch(target,{sid:e.answer(sid)}))
