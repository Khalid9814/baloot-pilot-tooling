"""Cases u/w/x/z, positive, negative and expiry/precedence probes."""
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from owner_requests import Requests, TTL, conditional_dependencies
from merge_slot import askable
from sup.tests.test_enforce_0d import row


class RequestsTests(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.q=Requests(self.t.name,100000)
    def tearDown(self):self.t.cleanup()
    def test_u_pause_until_owner_merge_then_resume(self):
        r=row(2,owner_merge=True);self.q.reserve(r,'MERGE-APPROVAL',[r])
        self.assertEqual(self.q.decision([r])['pause'],'MERGE-APPROVAL')
        self.assertIsNone(self.q.decision([])['pause'])
    def test_u_request_stale_red_unreviewed_refused(self):
        for key in ['up_to_date','green','review_pass']:
            r=row(2,owner_merge=True,**{key:False})
            with self.assertRaises(ValueError):self.q.reserve(r,'MERGE-APPROVAL',[r])
    def test_u_pause_at_most_12h_new_head_re_request(self):
        r=row(2,owner_merge=True);self.q.reserve(r,'MERGE-APPROVAL',[r]);self.q.now+=TTL-1
        self.assertIsNotNone(self.q.decision([r])['pause']);self.q.now+=1
        self.assertIsNone(self.q.decision([r])['pause'])
        # F145: expiry releases a request for a fresh validated same-head attempt.
        self.q.reserve(r,'MERGE-APPROVAL',[r])
        self.assertEqual(self.q.load()['active']['attempt'],2)
        r['head']='b'*40;self.q.reserve(r,'MERGE-APPROVAL',[r]);self.assertIsNotNone(self.q.decision([r])['pause'])
    def test_w_ready_before_merge_is_askable_not_completion(self):
        self.assertTrue(askable(row(2,owner_merge=True),'MERGE-APPROVAL'))
        self.assertFalse(askable(row(2,owner_merge=True,state='MERGED'),'MERGE-APPROVAL'))
    def test_z_no_second_request_and_owner_pause_beats_github_priority(self):
        own=row(2,owner_merge=True);gh=row(1,github=True)
        self.q.reserve(own,'MERGE-APPROVAL',[own,gh]);gh['approved']=True
        self.assertEqual(self.q.decision([own,gh])['pause'],'MERGE-APPROVAL')
        with self.assertRaises(ValueError):self.q.reserve(gh,'GITHUB-APPROVAL',[own,gh])
    def test_z_ruleset_pause_then_exact_B3B_head_next(self):
        r=row(2,task_code='CI-READY-2-P1B3B');self.q.reserve(r,'OWN-RULESET-PRE',[r])
        self.assertEqual(self.q.decision([r])['pause'],'OWN-RULESET-PRE')
        self.assertEqual(self.q.decision([r],dict(pr=2,head='c'*40))['pause'],'OWN-RULESET-PRE')
        result=self.q.decision([r],dict(pr=2,head=r['head']))
        self.assertEqual(result,dict(pause=None,next=2))
        with self.assertRaises(ValueError):self.q.reserve(row(5,github=True),'GITHUB-APPROVAL',[r,row(5,github=True)])
    def test_z_expired_github_request_does_not_hold_next(self):
        for change in ['stale','review-lost','aged','newhead']:
            with tempfile.TemporaryDirectory() as d:
                q=Requests(d,100000);r=row(1,github=True);other=row(2,owner_merge=True)
                q.reserve(r,'GITHUB-APPROVAL',[r,other])
                with self.assertRaises(ValueError):q.reserve(other,'MERGE-APPROVAL',[r,other])
                if change=='stale':r['up_to_date']=False
                if change=='review-lost':r['review_pass']=False
                if change=='newhead':r['head']='b'*40
                if change=='aged':q.now+=TTL
                q.reserve(other,'MERGE-APPROVAL',[r,other]);self.assertEqual(q.decision([r,other])['pause'],'MERGE-APPROVAL')
    def test_z_pending_github_CI_does_not_retire_an_early_reviewed_question(self):
        r=row(1,github=True);other=row(2,owner_merge=True)
        self.q.reserve(r,'GITHUB-APPROVAL',[r,other]);r['green']=False
        with self.assertRaises(ValueError):self.q.reserve(other,'MERGE-APPROVAL',[r,other])
        self.assertEqual(self.q.load()['active']['kind'],'GITHUB-APPROVAL')
    def test_z_malformed_and_nonfinite_request_state_refuses(self):
        import json
        for stamp,head in [(float('nan'),'a'*40),(float('inf'),'a'*40),(100000,'z'*40)]:
            self.q.path.write_text(json.dumps(dict(active=dict(kind='MERGE-APPROVAL',pr=2,head=head,requested=stamp),retired=[],ruleset_next=None)))
            with self.assertRaises(ValueError):self.q.decision([row(2,owner_merge=True)])


class CaseX(unittest.TestCase):
    def test_x_only_named_point_class_a_yes_drops_edge(self):
        s=dict(depends_on=['A','B'],conditional_edges=[dict(dep='B',dropped_when='OWN-PAST-CONFIRM (23) answered yes (owner_evidence (a)); kept on no or while unanswered')])
        self.assertEqual(conditional_dependencies(s,lambda sid,p:dict(**{'class':'a'},answer='yes') if (sid,p)==('OWN-PAST-CONFIRM',23) else None),['A'])
        for record in [None,dict(**{'class':'c'},answer='yes'),dict(**{'class':'a'},answer='no')]:
            self.assertEqual(conditional_dependencies(s,lambda sid,p:record),['A','B'])
        self.assertEqual(conditional_dependencies(s,lambda sid,p:dict(**{'class':'a'},answer='yes') if p==22 else None),['A','B'])


if __name__=='__main__':unittest.main()
