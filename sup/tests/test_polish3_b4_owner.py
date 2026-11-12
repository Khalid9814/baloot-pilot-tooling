"""G119: chain-backed round trips through the actual completion consumers."""
import copy
import json
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from plan_owner import Owner, CHAIN
from plan_records import sha
from plan_completion import Completion
from sup.tests import test_owner_ledger_chain as fixtures
from sup.tests.test_enforce_0c import Provider,rec,slice_

class OwnerContracts(unittest.TestCase):
    def owner(self,question,answer='yes',later=None,subject='#7'):
        f=fixtures.OwnerChain();f.setUp()
        block=f'- 2026-11-12T00:00:00Z OWNER chat {subject} Question: «{question}» Answer verbatim: «{answer}»'
        ledger=f.ledger+block+'\n'
        if later:ledger+=f'- 2026-11-12T00:00:01Z OWNER chat {subject} Question: «{question}» Answer verbatim: «{later}»\n'
        chain=CHAIN.encode(CHAIN.inventory(ledger,f.plan))
        return Owner(f.plan,lambda:ledger,lambda:chain,expected_head=CHAIN.decode(chain)[-1][3]),dict(evidence_url='ledger:2026-11-12T00:00:00Z',evidence_sha256=sha(block.encode()))
    def disposition(self,question=None,answer='yes',later=None,attempted=True):
        p=Provider();p.owner,ref=self.owner(question or ('Approve LOCAL-GATE-DISPOSITION for #7 at '+'a'*40+'?'),answer,later)
        p.postmerge_attempted=lambda _:attempted
        e=Completion({'slices':[]},[rec('S',kind='LOCAL-GATE-DISPOSITION',**ref)],p)
        return e.local_disposition('S',dict(number=7,merge_commit_sha='a'*40))
    def test_G119_disposition_real_chain_positive_wrong_action_pr_commit_and_revocation(self):
        self.assertTrue(self.disposition())
        self.assertFalse(self.disposition(attempted=False))
        self.assertFalse(self.disposition(question='Approve LOCAL-GATE-DISPOSITION for #7 at '+'b'*40+'?'))
        for kw in (dict(question='Authorize LOCAL-GATE-EXCEPTION for #7?'),
                   dict(question='Approve LOCAL-GATE-DISPOSITION for #8 at '+'a'*40+'?'),
                   dict(answer='no'),dict(later='no')):
            with self.subTest(kw=kw),self.assertRaises(ValueError):self.disposition(**kw)
    def test_G119_exception_round_trip_and_wrong_pr_or_action(self):
        for question,allowed in [('Authorize LOCAL-GATE-EXCEPTION for #7?',True),
                                 ('Authorize LOCAL-GATE-EXCEPTION for #8?',False),
                                 ('Approve LOCAL-GATE-DISPOSITION for #7 at '+'a'*40+'?',False)]:
            p=Provider();p.owner,ref=self.owner(question)
            e=Completion({'slices':[]},[rec('S',kind='LOCAL-GATE-EXCEPTION',**ref)],p)
            if allowed:self.assertTrue(e.local_exception('S',dict(number=7)))
            else:
                with self.assertRaises(ValueError):e.local_exception('S',dict(number=7))
    def generated(self,question=None,answer='yes',later=None,edit=None):
        p=Provider();parent=slice_('CENSUS');child=slice_('CHILD',kind='PR',generated_by='CENSUS',order=1.001)
        bundle=[child];digest=sha(json.dumps(bundle,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode())
        p.owner,ref=self.owner(question or f'Approve mini-replan CENSUS sha256={digest}?',answer,later,subject='CENSUS')
        reviews=[]
        for agent in ('Claude','Codex'):
            review=dict(slice_id='CENSUS',sha256=digest,outcome='PASS',reviewer=dict(agent=agent,model=agent,instance=agent+' reader'))
            reviews.append(p.save(agent,review))
        value=dict(slices=bundle,digest=digest,owner=ref,reviews=reviews,author=dict(agent='supervisor',instance='supervisor'))
        if edit:edit(value)
        record=rec('CENSUS',kind='MINI-REPLAN-APPROVED',**p.save('proposal',value))
        return Completion({'slices':[parent,child]},[record],p).generated(child)
    def test_G119_mini_replan_chain_digest_independence_and_later_decision(self):
        self.assertTrue(self.generated())
        for kw in (dict(answer='no'),dict(later='no'),dict(question='CENSUS approve?'),
                   dict(question='Approve mini-replan CENSUS sha256='+'b'*64+'?'),
                   dict(question='Approve mini-replan OTHER sha256='+'b'*64+'?'),
                   dict(edit=lambda a:a['reviews'].pop()),
                   dict(edit=lambda a:a.update(author=dict(agent='Claude',instance='Claude reader'))),
                   dict(edit=lambda a:a.update(digest='0'*64))):
            with self.subTest(kw=kw):self.assertFalse(self.generated(**kw))

if __name__=='__main__':unittest.main()
