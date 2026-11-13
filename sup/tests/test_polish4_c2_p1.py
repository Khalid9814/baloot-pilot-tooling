"""Cross-row contracts: real ownership/verification boundaries in temporary fixtures."""
import fcntl, importlib.util, json, os, sys, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
SUP=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SUP))

class CrossRowP1(unittest.TestCase):
    def test_G037_effective_plan_identity(self):
        from merge_enforcement import effective_policy_plan
        from types import SimpleNamespace
        plan={'slices':[{'slice_id':'generated'}]}
        self.assertIs(effective_policy_plan(SimpleNamespace(effective_plan=plan,completion=SimpleNamespace(plan=plan))),plan)
        with self.assertRaises(ValueError):effective_policy_plan(SimpleNamespace(effective_plan=plan,completion=SimpleNamespace(plan={})))

    def test_G038_reviewed_exact_edge_cut(self):
        from plan_amendment import apply_amendment
        from plan_records import sha
        plan={'_source_sha256':'a'*64,'slices':[{'slice_id':'A','depends_on':['B'],'dependency_kinds':{'B':'DONE'},'acceptance':['old']}], 'deferral_sets':{'O':{'deferred':['B'],'edges_cut_by_owner_mini_replan':[['A','B']]}}}
        payload={'kind':'DEFERRAL_AMENDMENT','source_sha256':'a'*64,'owner':'O','edges':[['A','B']],'acceptance':{'A':{'before':['old'],'after':['new']}},'author':{'agent':'supervisor','instance':'s','model':'m'}}
        raw=json.dumps(payload).encode();digest=sha(raw)
        reviews=[{'reviewer':{'agent':a,'instance':a,'model':a},'slice_id':'O','sha256':digest,'outcome':'PASS'} for a in ('Claude','Codex')]
        class P:
            def read(self,url):return raw if url=='proposal' else json.dumps(reviews[int(url)]).encode()
            class owner:
                @staticmethod
                def approved(sid,row):return {'question':f'Approve deferral amendment O sha256={digest}?'}
        wrapper={'proposal':{'evidence_url':'proposal','evidence_sha256':digest},'reviews':[{'evidence_url':str(i),'evidence_sha256':sha(json.dumps(r).encode())} for i,r in enumerate(reviews)],'owner':{}}
        result=apply_amendment(plan,wrapper,P());self.assertEqual(result['slices'][0]['depends_on'],[]);self.assertEqual(plan['slices'][0]['depends_on'],['B'])
        raw=json.dumps(dict(payload,edges=[['A','C']])).encode()
        with self.assertRaises(ValueError):apply_amendment(plan,wrapper,P())

    def test_G039_sealed_agreement_inventory(self):
        from plan_agreement import sealed_directory
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/'inputs.md').write_text('sealed')
            class P:
                inputs={}
                def file(self,p):return Path(p).read_bytes()
            p=P()
            with sealed_directory(p,root) as saved:self.assertEqual((saved/'inputs.md').read_text(),'sealed')
            self.assertIn('agreement-inventory:'+str(root),p.inputs)
            class Replay:
                def file(self,path):return p.inputs[str(path)]
                def agreement_inventory(self,path):return json.loads(p.inputs['agreement-inventory:'+str(path)])
            (root/'inputs.md').write_text('changed')
            with sealed_directory(Replay(),root) as saved:self.assertEqual((saved/'inputs.md').read_text(),'sealed')

    def test_G041_inventory_deletion_overrides_newer_worker(self):
        from decision_inventory import snapshot,reconcile,verified
        with tempfile.TemporaryDirectory() as d:
            central=Path(d)/'central';worker=Path(d)/'worker';central.mkdir();worker.mkdir()
            (central/'github-ci-only-task-A').write_text('grant');reconcile(worker,snapshot(central));self.assertTrue(verified(worker,'github-ci-only-task-A'))
            (central/'github-ci-only-task-A').unlink();reconcile(worker,snapshot(central))
            self.assertFalse((worker/'github-ci-only-task-A').exists());self.assertFalse(verified(worker,'github-ci-only-task-A'))

    def test_G042_dead_claim_and_working_retired_together(self):
        from claim_identity import retire_dead
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);claim=state/'claimlock-7';claim.mkdir();(claim/'holder').write_text('khalidWorks 999999999');(claim/'identity.json').write_text(json.dumps({'pid':999999999,'boot':'old','created':1}));(state/'working-7').write_text('999999999')
            self.assertTrue(retire_dead(state,7));self.assertFalse(claim.exists());self.assertFalse((state/'working-7').exists())
            (state/'working-8').write_text(str(os.getpid()));self.assertFalse(retire_dead(state,8))
            (state/'working-9').write_text('999999999');self.assertTrue(retire_dead(state,9));self.assertFalse((state/'working-9').exists())

    def test_G044_slow_invariant_does_not_starve_next(self):
        from observation_budget import collect
        published=[]
        def slow():time.sleep(2);return {}
        result=collect([('slow',slow),('fast',lambda:{'fast':('WARN','observed')})],budget=.03,publish=lambda rows:published.append(dict(rows)))
        self.assertIn('slow',result);self.assertIn('fast',result);self.assertIn('slow',published[0])

    def test_G046_shared_consumer_excludes_retirement(self):
        from resource_lifetime import lease,retire
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'run';p.mkdir()
            with lease(p):self.assertFalse(retire(p,lambda _:True))
            self.assertTrue(retire(p,lambda _:True));self.assertFalse(p.exists())

    def test_G048_unknown_and_active_temp_protected(self):
        from resource_lifetime import lease,retire,owned
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'gate-tmp-test';p.mkdir()
            self.assertFalse(retire(p,lambda _:True,require_owner=True))
            with lease(p,owner=True):self.assertTrue(owned(p));self.assertFalse(retire(p,lambda _:True,require_owner=True))
            self.assertTrue(retire(p,lambda _:True,require_owner=True))

    def test_G049_handled_incident_still_stops(self):
        from pr_lifecycle import transact
        with tempfile.TemporaryDirectory() as d:
            s=Path(d);(s/'ESCALATE-7.handled').write_text('7 nochange-owner incident');(s/'owner-continue-7').touch()
            self.assertTrue(transact(s,7,'state')['stopped'])
            with self.assertRaises(ValueError):transact(s,7,'check')

class SealedAgreementEntryPoint(unittest.TestCase):
    def test_G039_normal_agreement_verifies_after_live_sources_removed(self):
        from sup.tests.test_packet_agreement import AgreementTests, BASE
        from plan_agreement import check
        from packet_agreement import document
        fixture=AgreementTests();fixture.setUp();self.addCleanup(fixture.tearDown)
        # Plan intent is source identity, not packet scope or approach.
        inputs,_=document(fixture.d/'inputs.md')
        class Provider:
            def __init__(self):self.inputs={}
            def agreement_directory(self):return fixture.root
            def file(self,path):
                raw=Path(path).read_bytes();self.inputs[str(path)]=raw;return raw
            def api(self,path):return fixture.posted
            class owner:
                @staticmethod
                def blocks():return []  # explicit legacy fixture authority; no plan-scope decisions
                @staticmethod
                def block(source):return 'S1: do this exact task'
        provider=Provider();item=dict(slice_id='S1',packet_state='TO_WRITE',legacy_agreement=True)
        live=check(provider,item,fixture.installed,BASE)
        saved=dict(provider.inputs)
        class Replay(Provider):
            def surface_fact(self,key):return json.loads(saved[key])
            def file(self,path):return saved[str(path)]
            def agreement_inventory(self,path):return json.loads(saved['agreement-inventory:'+str(path)])
        import shutil
        shutil.rmtree(fixture.d);fixture.installed.unlink()
        replay=check(Replay(),item,fixture.installed,BASE)
        self.assertEqual(replay,live)
