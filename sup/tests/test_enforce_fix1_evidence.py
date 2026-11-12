"""Fetched comment coordinates constrain evidence; identity signing is deferred."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from sup.tests import review_fixture
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from plan_evidence import Provider
from plan_records import sha
from plan_heavy import light_basis
from merge_enforcement import published_evidence
from merge_slot import review_pass

H='a'*40
URL='https://github.com/Khalid9814/baloot-platform/pull/7#issuecomment-8'
STAMP='2026-11-11T00:00:00Z'

def comment(head=H):
    return dict(id=8,html_url=URL,issue_url='https://api.github.com/repos/Khalid9814/baloot-platform/issues/7',created_at=STAMP,updated_at=STAMP,user=dict(login='Khalid9814'),body='Claude review PASS at head '+head)

class EvidenceBoundaries(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.state=Path(self.tmp.name);self.c=comment()
        self.api=review_fixture.install(self.state,self.c,7,H)

    def test_head_and_fetched_metadata_required(self):
        c=self.c;record=f'7 {H} pid {URL} 8 {STAMP}'
        self.assertTrue(review_pass(self.state,7,H,[c],record,api=self.api))
        self.assertFalse(review_pass(self.state,7,'b'*40,[c],record,api=self.api))
        for key,value in [('id',9),('html_url',URL+'1'),('updated_at',''),('issue_url','wrong')]:
            with self.subTest(key=key):
                bad=dict(c,**{key:value})
                try:accepted=review_pass(self.state,7,H,[bad],record,api=self.api)
                except ValueError:accepted=False
                self.assertFalse(accepted)
        c['updated_at']='2026-11-11T00:01:00Z'
        self.assertFalse(review_pass(self.state,7,H,[c],record,api=self.api))
    def test_later_edited_changes_overrides_older_pass(self):
        c=comment();bad=dict(c,id=9,html_url=URL.replace('-8','-9'),updated_at='2026-11-11T00:01:00Z',body='Claude review CHANGES REQUESTED at head '+H)
        self.assertFalse(review_pass(self.state,7,H,[bad,c],f'7 {H} pid'))
    def test_merge_decision_urls_must_be_fetched_and_verified(self):
        r=dict(head=H,agreement='posted',author_assessment={'complete':True},decisions=[dict(model=x,head=H,verdict='PASS',published_url='https://github.com/forged') for x in ['Claude','Codex']])
        raw=json.dumps(r).encode()
        self.assertFalse(published_evidence('MERGE_RECORD: https://github.com/record '+sha(raw),H,lambda url:raw))
    def test_published_source_id_and_update_time_are_fetched(self):
        p=Provider.__new__(Provider);c=comment();c['body']=json.dumps(dict(head=H,verdict='PASS',model='Claude'))
        p.api=lambda path:copy.deepcopy(c);p.read=lambda url:c['body'].encode()
        ref=dict(published_url=URL,published_sha256=sha(c['body'].encode()),comment_id=8,updated_at=STAMP)
        self.assertEqual(p.published(ref)['head'],H)
        for key,value in [('comment_id',9),('updated_at','2026-11-11T00:01:00Z'),('published_sha256','c'*64)]:
            with self.subTest(key=key),self.assertRaises(ValueError):p.published(dict(ref,**{key:value}))
    def test_named_owner_gate_rejects_other_tasks_legitimate_approval(self):
        p=Provider.__new__(Provider);p.plan=dict(slices=[dict(slice_id='OWN-GH-X',kind='OWNER')]);p.owner=type('Owner',(),{'exact':lambda *a:True})()
        r=dict(pr=9,head=H,diff='b'*64,ledger='ledger:valid');raw=json.dumps(r).encode()
        p.read=lambda u:raw;p.pr=lambda n:dict(number=n,title='fix (Y)',body='(Y)',head=dict(sha=H,ref='impl-y'))
        p.github_diff=lambda pr:'b'*64
        self.assertFalse(p.owner_gate('OWN-GH-X',dict(evidence_url='approval',evidence_sha256=sha(raw))))
        p.pr=lambda n:dict(number=n,title='fix (X)',body='(X)',head=dict(sha=H,ref='impl-x'))
        self.assertTrue(p.owner_gate('OWN-GH-X',dict(evidence_url='approval',evidence_sha256=sha(raw))))
        self.assertFalse(p.owner_gate('OWN-GH-X',dict(evidence_url='approval',evidence_sha256=sha(raw)),10))
        p.plan['slices'].append(dict(slice_id='X',kind='PR',owner_gate_item='OWN-GH-X',pr=10))
        self.assertFalse(p.owner_gate('OWN-GH-X',dict(evidence_url='approval',evidence_sha256=sha(raw))))
    def test_dependabot_basis_is_the_exact_chained_seed_row(self):
        class Owner:
            def blocks(self):return [('9999-9999','- 2026-11-11T09:00:00Z OWNER chat Question: «Dependabot for one PR?» Answer verbatim: «نعم»')]
        pr=dict(title='fix',user=dict(login='dependabot[bot]'))
        self.assertFalse(light_basis(Owner(),pr,[]))
        data=json.loads((Path(__file__).parent/'fixtures/owner-chain-seed.json').read_text())
        seed=next(r for r in data['blocks'] if r['ledger_lines']=='2242-2242')
        owner=Owner();owner.blocks=lambda:[('2242-2242',seed['block'])]
        self.assertTrue(light_basis(owner,pr,[]))
        owner.blocks=lambda:[('2242-2242',seed['block']+' altered')]
        self.assertFalse(light_basis(owner,pr,[]))
