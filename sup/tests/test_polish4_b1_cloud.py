"""Collector regressions using the real bridge and disposable GitHub/state fixtures."""
import json
from sup.tests.test_polish3_b2_cloud import Cloud as Fixture, HEAD


class Cloud(Fixture):
    def test_G021_first_pending_pass_preserves_independent_blocker(self):
        self.busy(); self.state['threads']=1; self.state['comments']=[self.result('PASS')]
        evidence=self.s/'evidence-7.md'; evidence.write_text('REAL BLOCKER: head-only safety test failed\n')
        self.run_bridge(NODISPATCH='1',MARK_OK='1')
        self.assertEqual(evidence.read_text(),'REAL BLOCKER: head-only safety test failed\n')
        self.state=json.loads((self.root/'state.json').read_text()); self.state['threads']=0
        self.run_bridge(NODISPATCH='1',MARK_OK='1')
        self.assertEqual(evidence.read_text(),'REAL BLOCKER: head-only safety test failed\n')
        labels={l['name'] for l in json.loads((self.root/'state.json').read_text())['pr']['labels']}
        self.assertIn('autopilot:needs-fix',labels)
        self.assertNotIn('autopilot:prepared',labels)

    def test_G021_independent_in_place_write_cannot_mutate_attempt_provenance(self):
        from sup.tests.test_audit8_b2_cloud import ATTEMPT
        self.busy(); self.state['threads']=1; self.state['comments']=[self.result('PASS')]
        self.run_bridge(NODISPATCH='1',MARK_OK='1')
        pending=self.c/'results'/(ATTEMPT+'.pending-evidence.md')
        before=pending.read_bytes()
        (self.s/'evidence-7.md').write_text('new independent blocker')
        self.assertEqual(pending.read_bytes(),before)
        self.state=json.loads((self.root/'state.json').read_text());self.state['threads']=0
        self.run_bridge(NODISPATCH='1',MARK_OK='1')
        self.assertEqual((self.s/'evidence-7.md').read_text(),'new independent blocker')

    def test_G080_consumed_equivalent_guidance_allows_pending_settlement(self):
        self.busy(); self.state['threads']=1; self.state['comments']=[self.result('PASS')]
        (self.s/'guidance-7.md').write_text('Binding ruling unchanged\n')
        self.run_bridge(NODISPATCH='1',MARK_OK='1')
        (self.s/'guidance-7.md').rename(self.s/'guidance-used-7-round1.md')
        self.state=json.loads((self.root/'state.json').read_text()); self.state['threads']=0
        self.run_bridge(NODISPATCH='1',MARK_OK='1')
        labels={l['name'] for l in json.loads((self.root/'state.json').read_text())['pr']['labels']}
        self.assertIn('autopilot:prepared',labels)
        self.assertFalse((self.s/'evidence-7.md').exists())

    def test_G081_deleted_side_and_empty_head_are_actionable_but_invented_paths_refuse(self):
        from sup.tests.test_audit8_b2_cloud import ATTEMPT, INPUT
        deployment=self.c/'deployments';deployment.mkdir(exist_ok=True)
        (deployment/(ATTEMPT+'.json')).write_text(json.dumps(dict(attempt=ATTEMPT,head=HEAD,base='b'*40,input_sha256=INPUT)))
        gh=self.root/'bin/gh';text=gh.read_text()
        text=text.replace(" if '/contents/' in endpoint:", " if '/compare/' in endpoint:\n  print(json.dumps({'files':[{'filename':'deleted.py','status':'removed'}]}));sys.exit()\n if '/contents/' in endpoint:")
        gh.write_text(text)
        self.state['files']['deleted.py']='safety assertion\n'
        self.state['files']['empty.py']=''
        for finding in (dict(target='deleted-file',path='deleted.py',line=1,base='b'*40,reason='Required test was deleted'),
                        dict(path='empty.py',line=1,reason='Required content was emptied')):
            self.busy();self.state['comments']=[self.result(findings=[finding])]
            self.run_bridge(NODISPATCH='1')
            self.assertFalse((self.c/'busy/session').exists())
            self.assertIn(finding['path'],(self.s/'evidence-7.md').read_text())
        self.busy();self.state['comments']=[self.result(findings=[dict(target='deleted-file',path='invented.py',line=1,base='b'*40,reason='forged')])]
        self.run_bridge(NODISPATCH='1')
        self.assertTrue((self.c/'busy/session').exists())


def load_tests(loader,tests,pattern):
    return __import__('unittest').TestSuite(Cloud(n) for n in Cloud.__dict__ if n.startswith('test_G'))
