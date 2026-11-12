"""G088 exact-diff request renewal. Existing enforcement-selftest discovery."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SUP))
import owner_requests as requests
from sup.tests.test_enforce_0d import row
from sup.tests.owner_delivery_fixture import completion


class DiffRenewal(unittest.TestCase):
    def fixture(self,root,woken):
        q=requests.Requests(root,1000);r=row(7,github=True,diff='c'*64)
        q._reserve(r,'GITHUB-APPROVAL',[r])
        marker=root/'github-asked'/('7-'+r['head']);marker.parent.mkdir();marker.touch()
        data=q.load();data['active']['delivery']=dict(outbox=str(root/'outbox'),block='question',
            key='key',wake=['wake'],marker=str(marker),attempts=1,next_retry=1060,woken=woken)
        if woken:data['active']['delivery']['completion']=completion('key','question')
        q.save(data)
        return q,r,marker

    def test_G088_refresh_retires_changed_diff_and_renews_same_head(self):
        for woken in (False,True):
            with self.subTest(woken=woken),tempfile.TemporaryDirectory() as tmp:
                q,r,marker=self.fixture(Path(tmp),woken)
                q.decision([r]);self.assertTrue(marker.exists());self.assertIsNotNone(q.load()['active'])
                fresh=dict(r,diff='d'*64)
                q.decision([fresh]);self.assertIsNone(q.load()['active']);self.assertFalse(marker.exists())
                active=q._reserve(fresh,'GITHUB-APPROVAL',[fresh])
                self.assertEqual(active['diff'],fresh['diff']);self.assertEqual(active['attempt'],2)

    def test_G088_delivered_retry_revalidates_without_resending_unchanged_question(self):
        with tempfile.TemporaryDirectory() as tmp:
            q,r,marker=self.fixture(Path(tmp)/'state',True)
            with patch('merge_slot.collect',return_value=[r]),patch('owner_requests.subprocess.run') as wake:
                self.assertEqual(requests.deliver_questions(q.root,1060),0);wake.assert_not_called()
            self.assertTrue(marker.exists())
            with patch('merge_slot.collect',return_value=[dict(r,diff='d'*64)]),patch('owner_requests.subprocess.run') as wake:
                self.assertEqual(requests.deliver_questions(q.root,1061),0);wake.assert_not_called()
            q.now=1061
            self.assertIsNone(q.load()['active']);self.assertFalse(marker.exists())

    def test_G088_answered_diff_is_terminal_only_for_its_exact_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            q,r,_=self.fixture(Path(tmp),True)
            q.decision([dict(r,approved=True)])
            with self.assertRaises(ValueError):q._reserve(r,'GITHUB-APPROVAL',[r])
            changed=dict(r,diff='d'*64)
            self.assertEqual(q._reserve(changed,'GITHUB-APPROVAL',[changed])['diff'],changed['diff'])

    def test_G088_real_asker_renews_delivered_same_head_after_main_diff_change(self):
        from sup.tests import test_github_ask as fixture
        f=fixture.GithubAsk();f.setUp();self.addCleanup(f.tearDown)
        isolated=patch.dict(os.environ,PILOT_PLAN=f.d+'/missing-plan')
        isolated.start();self.addCleanup(isolated.stop)
        # Stack another .github change below the current PR, then merge precisely
        # that lower commit into main; the upper head remains byte-identical.
        w=f.d+'/w'
        f.g('git','checkout','-q','--detach',f.base,cwd=w)
        (Path(w)/'.github/workflows/ci.yml').write_text('on: push\n# lower change\n')
        f.g('git','commit','-qam','lower',cwd=w);lower=f.g('git','rev-parse','HEAD',cwd=w)
        (Path(w)/'.github/workflows/new.yml').write_text('on: pull_request\nx: 1\n')
        f.g('git','add','-A',cwd=w);f.g('git','commit','-qm','upper',cwd=w)
        f.head=f.g('git','rev-parse','HEAD',cwd=w)
        f.g('git','update-ref','-d','refs/pull/7/head',cwd=f.d+'/origin.git')
        f.g('git','push','-q','origin','HEAD:refs/pull/7/head',cwd=w)
        (Path(f.d)/'state/sup-reviewed').write_text(f'7 {f.head} pid https://github.com/Khalid9814/baloot-platform/pull/7#issuecomment-8 8 2026-11-11T00:00:00Z\n')
        f.write_stubs();result=f.run_ask();self.assertEqual(result.returncode,0,result.stderr)
        first=requests.Requests(Path(f.d)/'state',__import__('time').time()).load()['active']
        self.assertIsNotNone(first,result.stdout+result.stderr)
        f.g('git','push','-q','origin',lower+':main',cwd=w)
        f.base=lower;f.write_stubs();self.assertEqual(f.run_ask().returncode,0)
        fresh=requests.Requests(Path(f.d)/'state',__import__('time').time()).load()['active']
        self.assertEqual(fresh['head'],first['head']);self.assertNotEqual(fresh['diff'],first['diff'])
        self.assertEqual(fresh['attempt'],2)
        self.assertEqual(f.req().count('## '),2)


if __name__=='__main__':unittest.main()
