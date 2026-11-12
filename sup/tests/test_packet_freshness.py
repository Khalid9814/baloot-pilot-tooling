"""Case-a PR freshness: complete mapping, not an assumption about squash history."""
import json
import tempfile
from pathlib import Path
import unittest
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from unittest.mock import patch
from sup.tests.test_plan_enforcement import PN,git_repo,commit,sh,Base,sl,BASE

class FreshnessTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.repo=git_repo(self.root/'repo');self.base=sh(self.repo,'git','rev-parse','HEAD')
        self.rows=[]
        for i in range(2):
            commit(self.repo,'f'+str(i),str(i));self.rows.append(dict(number=i+1,merge_commit_sha=sh(self.repo,'git','rev-parse','HEAD')))
        sh(self.repo,'git','update-ref','refs/remotes/origin/main','HEAD')
    def tearDown(self):self.tmp.cleanup()
    def test_two_distinct_prs(self):self.assertEqual(PN.git_merges_since(self.repo,self.base,self.rows),2)
    def test_unmapped_commit_refused(self):
        with self.assertRaisesRegex(PN.Fatal,'unmappable'):PN.git_merges_since(self.repo,self.base,self.rows[:1])
    def test_unrelated_historical_merge_sha_does_not_require_local_object(self):
        # F187: only the complete mapped base..main range affects packet age.
        self.assertEqual(PN.git_merges_since(self.repo,self.base,[*self.rows,dict(number=9,merge_commit_sha='f'*40)]),2)
    def test_incomplete_listing_refused(self):
        with self.assertRaisesRegex(PN.Fatal,'complete merged-PR'):PN.git_merges_since(self.repo,self.base)
    def test_duplicate_pr_refused(self):
        with self.assertRaisesRegex(PN.Fatal,'duplicate'):PN.git_merges_since(self.repo,self.base,[*self.rows,self.rows[0]])
    def test_all_pages_no_date_floor(self):
        rows=[dict(number=n,title=str(n),merged_at='2020-01-01',merge_commit_sha='a'*40,base=dict(ref='main')) for n in range(1,101)]
        with patch.object(PN,'gh',side_effect=[json.dumps(rows),'[]']) as gh:
            self.assertEqual(len(PN._fetch_all_merged_pages(self.root)),100)
            self.assertIn('page=2',gh.call_args_list[-1].args[1][-1])
    def test_malformed_api_page_refused(self):
        with patch.object(PN,'gh',return_value='{}'):
            with self.assertRaisesRegex(PN.Fatal,'incomplete'):PN._fetch_all_merged_pages(self.root)

class HandoffAgreementTests(Base):
    def test_merged_listing_memoized_per_main_head(self):
        # Lesson 349: the full listing is re-paged only when GitHub's main head changes.
        import tempfile,os
        home=tempfile.mkdtemp(); row={'number':1,'title':'t','merged_at':'2026-01-01T00:00:00Z','merge_commit_sha':'b'*40,'base':{'ref':'main'},'updated_at':'2026-01-01T00:00:00Z'}
        with patch.dict(os.environ,{'HOME':home}):
            with patch.object(PN,'gh',side_effect=['a'*40,json.dumps([row])]):self.assertEqual(len(PN.fetch_all_merged(self.root)),1)
            with patch.object(PN,'gh',side_effect=['a'*40]) as gh:self.assertEqual(len(PN.fetch_all_merged(self.root)),1);self.assertEqual(gh.call_count,1)
            with patch.object(PN,'gh',side_effect=['c'*40,'[]']) as gh:self.assertEqual(PN.fetch_all_merged(self.root),[row]);self.assertEqual(gh.call_count,2)
        with patch.object(PN,'gh',return_value='not-a-sha'):
            with self.assertRaisesRegex(PN.Fatal,'main head unreadable'):PN.fetch_all_merged(self.root)
    def test_changed_agreement_during_admission_never_handed_off(self):
        s=sl('S1',1);packet=self.packet(s);env=self.env();calls=[]
        def agreement(*args):
            calls.append(1);return dict(packet_sha256=__import__('hashlib').sha256(packet.read_bytes()).hexdigest(),agreement_sha256=str(len(calls)))
        env.agreement=agreement
        out=PN.evaluate(dict(slices=[s],execution_policy=dict(packet_agreement='required')),[],env)
        handoff=self.root/'handoff';handoff.mkdir()
        with self.assertRaisesRegex(PN.Fatal,'agreement changed'):PN.write_handoff(handoff,out['slice'],env)
        self.assertEqual(list(handoff.iterdir()),[])

if __name__=='__main__':unittest.main()
