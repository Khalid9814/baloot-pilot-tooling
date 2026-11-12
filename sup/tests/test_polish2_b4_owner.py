"""Owner authorization must bind action and the latest chained decision."""
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from plan_owner import Owner
from plan_records import sha
from sup.tests import test_owner_ledger_chain as fixture_chain


class Decisions(unittest.TestCase):
    def owner(self,entries,slices=()):
        f=fixture_chain.OwnerChain();f.setUp()
        ledger=f.ledger+''.join(f'- 2026-11-12T00:00:{i:02}Z OWNER chat {block}\n' for i,block in enumerate(entries))
        plan=dict(f.plan,slices=list(slices));chain=fixture_chain.CHAIN.encode(fixture_chain.CHAIN.inventory(ledger,plan))
        return Owner(plan,lambda:ledger,lambda:chain,expected_head=fixture_chain.CHAIN.decode(chain)[-1][3])

    def row(self,second=0,**kw):return dict(evidence_url=f'ledger:2026-11-12T00:00:{second:02}Z',**kw)

    def test_G038_stop_deny_and_unbound_yes_cannot_grant_exception(self):
        for q in ['Stop the LOCAL-GATE-EXCEPTION for #7?', 'Do not approve #7?', '#7 coffee?',
                  'Authorize LOCAL-GATE-DISPOSITION for #7?']:
            owner=self.owner([f'#7 Question: «{q}» Answer verbatim: «yes»'])
            with self.subTest(q=q),self.assertRaises(ValueError):
                owner.approved('#7',self.row(kind='LOCAL-GATE-EXCEPTION'))

    def test_G038_positive_typed_and_exact_adopted_question(self):
        o=self.owner(['#7 Question: «Authorize LOCAL-GATE-EXCEPTION for #7?» Answer verbatim: «yes»'])
        self.assertEqual(o.approved('#7',self.row(kind='LOCAL-GATE-EXCEPTION'))['answer'],'yes')
        q='Ship this scoped change?';o=self.owner([f'S Question: «{q}» Answer verbatim: «yes»'],[dict(slice_id='S',question_en=q)])
        self.assertEqual(o.approved('S',self.row())['answer'],'yes')

    def test_G039_later_refusal_condition_and_branch_change_supersede(self):
        for answer in ['no','yes if tests pass','no\nstop this change','staging']:
            o=self.owner(['S Question: «S approve?» Answer verbatim: «yes»',
                          f'S Question: «S approve?» Answer verbatim: «{answer}»'])
            with self.subTest(answer=answer),self.assertRaises(ValueError):o.approved('S',self.row())

    def test_G039_distinct_actions_on_same_pr_do_not_revoke(self):
        for other in ['Approve LOCAL-GATE-DISPOSITION for #7 at '+('a'*40)+'?', 'GITHUB-APPROVAL for #7?']:
            o=self.owner(['#7 Question: «Authorize LOCAL-GATE-EXCEPTION for #7?» Answer verbatim: «yes»',
                          f'#7 Question: «{other}» Answer verbatim: «no»'])
            self.assertEqual(o.approved('#7',self.row(kind='LOCAL-GATE-EXCEPTION'))['answer'],'yes')

    def test_G123_exact_adopted_blocks_bind_all_points(self):
        f=fixture_chain.OwnerChain();f.setUp()
        for sid,indices,stamp in [('OWN-ECON-CONFIRM',[0],'2026-11-10T22:56:24Z'),
                                  ('OWN-HISTORY-CONFIRM',[1,2],'2026-11-10T23:26:39Z')]:
            blocks=[__import__('json').loads(f.rows[i][4]) for i in indices]
            import re
            if sid=='OWN-ECON-CONFIRM':
                answers=re.findall(r'-> OWNER: «([^«»]+)»',blocks[0])
            else:
                answers=[re.search(r'Answer verbatim: «([^«»]+)»',blocks[i])[1] for i in [1,0]]
            item=dict(slice_id=sid,kind='OWNER',owner_answer={f'Q{i+1}':'«'+a+'»' for i,a in enumerate(answers)})
            o=Owner(dict(f.plan,slices=[item]),lambda:f.ledger,lambda:f.text,expected_head=f.rows[-1][3])
            result=o.answer(sid,dict(evidence_url='ledger:'+stamp))
            self.assertEqual(len(result['points']),len(answers))
            self.assertEqual([p['answer'] for p in result['points'].values()],answers)
            from plan_completion import Completion
            class Provider:
                merged=[];owner=o
                def allowed_answers(self,s):return set()
            row=dict(sid=sid,kind='OWNER',outcome='PASS',attempt='1',evidence_url='ledger:'+stamp)
            self.assertTrue(Completion({'slices':[item]},[row],Provider()).done(sid))
            item['owner_answer']['Q1']='«yes»'
            with self.assertRaises(ValueError):o.answer(sid,row)

    def test_G123_partial_history_and_later_refusal_are_not_adoption(self):
        f=fixture_chain.OwnerChain();f.setUp()
        item=dict(slice_id='OWN-HISTORY-CONFIRM',kind='OWNER')
        o=Owner(dict(f.plan,slices=[item]),lambda:f.ledger,lambda:f.text,expected_head=f.rows[-1][3])
        with self.assertRaises(ValueError):o.answer(item['slice_id'],dict(evidence_url='ledger:2026-11-10T23:25:18Z'))
        import json,re
        econ=json.loads(f.rows[0][4]);answers=re.findall(r'-> OWNER: «([^«»]+)»',econ)
        item=dict(slice_id='OWN-ECON-CONFIRM',kind='OWNER',owner_answer={f'Q{i+1}':'«'+a+'»' for i,a in enumerate(answers)})
        o=self.owner(['OWN-ECON-CONFIRM Question: «Stop OWN-ECON-CONFIRM?» Answer verbatim: «no»'],[item])
        with self.assertRaises(ValueError):o.answer(item['slice_id'],dict(evidence_url='ledger:2026-11-10T22:56:24Z'))


if __name__=='__main__':unittest.main()
