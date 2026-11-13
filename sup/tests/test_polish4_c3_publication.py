import importlib.util,json,os,subprocess,sys,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
SUP=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SUP))
class Publication(unittest.TestCase):
    def test_G084_readonly_readiness_covers_scheduler_and_receipt_without_mutation(self):
        from queue_readiness import evaluate
        with tempfile.TemporaryDirectory() as d:
            s=Path(d);p=s/'task.md';raw='TASK_CODE: TASK\nGATE-MERGED: 7\nGATE-TASK-MERGED: DEP\nGATE-A1-DONE: A1-1\nEXPECTED_FILES: x.py\n';p.write_text(raw)
            facts=dict(open_prs=[],merged_prs=[{'title':'(DEP)'}],pr_states={'7':'CLOSED'},a1_status='| A1-1 | DONE |',dedicated=[],receipt=True,verifier=True,overlap=True)
            self.assertTrue(evaluate(p,s,facts)['ready'])
            for key,value in [('receipt',False),('verifier',False),('overlap',False),('pr_states',{'7':'OPEN'}),('a1_status',''),('merged_prs',[])]:
                self.assertFalse(evaluate(p,s,dict(facts,**{key:value}))['ready'],key)
            self.assertEqual(p.read_text(),raw)

    def test_G084_readonly_readiness_respects_canonical_task_custody(self):
        from queue_readiness import evaluate
        from task_custody import reserve
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);packet=state/'packet.md';raw='TASK_CODE: TASK\nEXPECTED_FILES: x.py\n';packet.write_text(raw)
            facts=dict(open_prs=[],receipt=True,verifier=True,overlap=True)
            self.assertTrue(evaluate(packet,state,facts)['ready'])
            lease=reserve(state,raw,'khalidWorks',os.getpid())
            self.assertFalse(evaluate(packet,state,facts)['ready'])
            own=dict(facts,own_task_generation=lease['generation'],own_task_pid=os.getpid())
            self.assertTrue(evaluate(packet,state,own)['ready'])
            self.assertFalse(evaluate(packet,state,dict(own,own_task_pid=os.getpid()+1))['ready'])

    def test_G085_terminal_receipt_requires_owned_attempt_and_publisher(self):
        from review_terminal import collect
        with tempfile.TemporaryDirectory() as d:
            s=Path(d);(s/'review-deployments').mkdir();dep=dict(pr=7,head='a'*40,attempt='owned',session='session',input_sha256='b'*64,dispatched_at=10)
            (s/'review-deployments/owned.json').write_text(json.dumps(dep))
            record=dict(version=1,kind='review-terminal',status='STALE',pr=7,head=dep['head'],attempt='owned',session='session',input_sha256=dep['input_sha256'],diagnostic='setup install failed rc=1',completed_at='2026-11-12T00:00:00Z')
            comment=dict(id=11,body='REVIEW-TERMINAL: '+json.dumps(record),user={'login':'Khalid9814'},created_at='2026-11-12T00:00:00Z',updated_at='2026-11-12T00:00:00Z',html_url='https://github.com/Khalid9814/baloot-platform/pull/7#issuecomment-11',issue_url='https://api.github.com/repos/Khalid9814/baloot-platform/issues/7')
            self.assertEqual(collect(s,7,dep['head'],'owned',dep['input_sha256'],'session',[comment],cursor=10)['record']['status'],'STALE')
            for change in ({'user':{'login':'untrusted'}},{'body':comment['body'].replace('owned','other')}):
                with self.assertRaises(ValueError):collect(s,7,dep['head'],'owned',dep['input_sha256'],'session',[dict(comment,**change)],cursor=10)

    def test_G092_historical_check_contract_is_exact_and_does_not_import_new_rules(self):
        from historical_checks import contract,verify
        pr=dict(number=7,head={'sha':'a'*40});row=contract(pr,'TASK',[{'context':'old','integration_id':3}],['task-job'])
        self.assertEqual(verify(row,pr,'TASK'),[{'context':'old','integration_id':3}])
        for bad in (dict(row,head='b'*40),dict(row,slice_id='OTHER'),dict(row,required=[])):
            with self.assertRaises(ValueError):verify(bad,pr,'TASK')

    def test_G099_exact_snapshot_hash_detects_same_second_changes(self):
        from state_generation import snapshot,pr_revision
        with tempfile.TemporaryDirectory() as d:
            s=Path(d);f=s/'evidence-7.md';f.write_text('old');os.utime(f,(10,10));before=pr_revision(snapshot(s),7)
            f.write_text('new');os.utime(f,(10,10));after=pr_revision(snapshot(s),7)
            self.assertNotEqual(before,after)

    def test_G099_requested_empty_pr_snapshot_gets_an_exact_acknowledgement(self):
        from sync_result import publish
        from state_generation import snapshot,pr_revision
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);expected=pr_revision(snapshot(state),7)
            row=publish(state,'ok','a'*64,pr=7)
            self.assertEqual(row['pr_revisions']['7'],expected)

    def test_G100_staged_state_revalidates_destination_and_never_truncates(self):
        from state_generation import snapshot,install
        with tempfile.TemporaryDirectory() as d:
            s=Path(d);(s/'evidence-7.md').write_text('before');baseline=snapshot(s)
            incoming=json.loads(json.dumps(baseline));import base64,hashlib
            incoming['files']['evidence-7.md']={'data':base64.b64encode(b'central').decode(),'sha256':hashlib.sha256(b'central').hexdigest()}
            (s/'evidence-7.md').write_text('concurrent')
            with self.assertRaises(ValueError):install(s,incoming,baseline)
            self.assertEqual((s/'evidence-7.md').read_text(),'concurrent')
            install(s,incoming,snapshot(s));self.assertEqual((s/'evidence-7.md').read_text(),'central')

    def test_G100_busy_pr_does_not_block_another_pr_state_generation(self):
        from state_generation import snapshot,install
        import base64,hashlib
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);(state/'claimlock-7').mkdir();(state/'evidence-7.md').write_text('owned worker evidence')
            baseline=snapshot(state);incoming=json.loads(json.dumps(baseline))
            for name,raw in [('evidence-7.md',b'central copy'),('guidance-8.md',b'fresh guidance')]:incoming['files'][name]=dict(data=base64.b64encode(raw).decode(),sha256=hashlib.sha256(raw).hexdigest())
            result=install(state,incoming,baseline)
            self.assertEqual((state/'evidence-7.md').read_text(),'owned worker evidence')
            self.assertEqual((state/'guidance-8.md').read_text(),'fresh guidance')
            self.assertEqual(result['files']['guidance-8.md'],incoming['files']['guidance-8.md'])

    def test_G101_worker_generation_does_not_follow_pointer_switch(self):
        from code_generation import materialize,pinned
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);src=root/'source';(src/'sup').mkdir(parents=True);(src/'prep.sh').write_text('old');(src/'sup/helper.py').write_text('old helper')
            from sup.tests.test_audit8_b4_sync import generation_fixture
            contents,modes,types=generation_fixture(root,{'baloot-autopilot3/prep.sh':b'old','baloot-autopilot3/sup/helper.py':b'old helper'})
            first=materialize(root,contents,'a'*40,modes,types)
            worker=pinned(root)
            materialize(root,dict(contents,**{'baloot-autopilot3/prep.sh':b'new','baloot-autopilot3/sup/helper.py':b'new helper'}),'b'*40,modes,types)
            self.assertEqual((worker/'baloot-autopilot3/sup/helper.py').read_text(),'old helper');self.assertNotEqual(worker,pinned(root));self.assertTrue(first.exists())

    def test_G102_fresh_generation_and_revision_success_required(self):
        from sync_result import success
        row=dict(version=1,status='ok',observed=1000,code_generation='a'*64,state_revision='b'*64,pr_revisions={'7':'c'*64})
        self.assertTrue(success(row,'a'*64,'c'*64,7,now=1010))
        for change in (dict(status='failed'),dict(observed=1),dict(observed=2000),dict(code_generation='d'*64),dict(pr_revisions={})):
            self.assertFalse(success(dict(row,**change),'a'*64,'c'*64,7,now=1010))

    def test_G102_manual_sync_publishes_durable_matching_results_on_both_hosts(self):
        from sup.tests.test_audit8_b4_sync import SyncTests
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);script=SyncTests().fixture(root)
            env=dict(os.environ,PATH=str(root/'bin')+':'+os.environ['PATH'],LOCAL_WORK=str(root/'local'),REMOTE_WORK=str(root/'remote'))
            r=subprocess.run(['bash','-c',script+'\nrun_handler ap3-sync'],env=env,capture_output=True,text=True,timeout=20)
            self.assertEqual(r.returncode,0,r.stdout+r.stderr)
            local=json.loads((root/'local/baloot-autopilot3/baloot-state/sync-result.json').read_text())
            remote=json.loads((root/'remote/baloot-autopilot3/baloot-state/sync-result.json').read_text())
            pointer=json.loads((root/'local/codex-tasks/.ap3-current.json').read_text())
            self.assertEqual(local,remote);self.assertEqual(local['status'],'ok');self.assertEqual(local['code_generation'],pointer['generation'])
            self.assertIn('SYNC-RESULT: ',r.stdout)

    def test_G104_structured_inventory_checks_worker_prereqs_and_versions(self):
        from host_prerequisites import TOOLS,compatible
        self.assertTrue({'npm','git','initdb','pg_ctl','createdb','psql'}<=set(TOOLS))
        self.assertTrue(compatible('node','v24.21.0'));self.assertFalse(compatible('node','v22.0.0'))
        self.assertTrue(compatible('initdb','initdb (PostgreSQL) 18.1'));self.assertFalse(compatible('initdb','PostgreSQL 17.2'))
        self.assertFalse(compatible('git','unreadable'))
    def test_G085_real_bridge_releases_trusted_terminal_without_code_verdict(self):
        from datetime import datetime,timezone
        from sup.tests.test_audit8_b2_cloud import Cloud,HEAD,ATTEMPT,INPUT
        f=Cloud();f.setUp();self.addCleanup(f.tmp.cleanup)
        busy=f.busy(age=10);fields=busy.read_text().split()
        stamp=datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        dep=dict(pr=7,head=HEAD,attempt=ATTEMPT,session='session',input_sha256=INPUT,dispatched_at=int(fields[2]))
        (f.s/'review-deployments').mkdir(exist_ok=True)
        (f.s/'review-deployments'/(ATTEMPT+'.json')).write_text(json.dumps(dep))
        terminal=dict(version=1,kind='review-terminal',status='INFRASTRUCTURE',pr=7,head=HEAD,attempt=ATTEMPT,session='session',input_sha256=INPUT,completed_at=stamp,diagnostic='npm ci failed with exit 1; retained setup output')
        f.state['comments']=[dict(id=12,user={'login':'Khalid9814'},created_at=stamp,updated_at=stamp,
            html_url='https://github.com/Khalid9814/baloot-platform/pull/7#issuecomment-12',issue_url='https://api.github.com/repos/Khalid9814/baloot-platform/issues/7',body='REVIEW-TERMINAL: '+json.dumps(terminal))]
        f.run_bridge(NODISPATCH='1')
        self.assertFalse(busy.exists());self.assertTrue((f.s/'review-terminal'/(ATTEMPT+'.json')).is_file())
        self.assertFalse((f.s/'evidence-7.md').exists());self.assertFalse((f.s/'fixcount-7').exists())

    def test_G092_provider_uses_frozen_contexts_and_new_merges_recheck_current_rules(self):
        from historical_checks import contract
        import plan_evidence
        pr=dict(number=7,head={'sha':'a'*40});head=pr['head']['sha']
        record=dict(required_check_contract=contract(pr,'TASK',[{'context':'old','integration_id':3}],['task-job']))
        with tempfile.TemporaryDirectory() as d:
            p=plan_evidence.Provider.__new__(plan_evidence.Provider);p.state=Path(d);p.inputs={'checks:'+head:b'exact checks'}
            p.file=lambda _:json.dumps({'task_required_contexts':['task-job']}).encode()
            p.api=lambda *a,**kw:(_ for _ in ()).throw(AssertionError('historical completion imported current rules'))
            with patch.object(plan_evidence,'required_green',return_value=True) as adjudicate:
                self.assertTrue(p.historical_ci_green(pr,record,'TASK'))
                self.assertEqual(adjudicate.call_args.args[1],[{'context':'old','integration_id':3}])
            p.api=lambda *a,**kw:[dict(type='required_status_checks',parameters={'required_status_checks':[{'context':'new'}]})]
            self.assertFalse(p.current_check_contract(pr,record,'TASK'))

    def test_G101_installer_ack_generation_matches_authoritative_source_inventory(self):
        from sup.tests.test_audit8_b4_sync import SyncTests
        from code_generation import source_generation,pinned
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);script=SyncTests().fixture(root)
            env=dict(os.environ,PATH=str(root/'bin')+':'+os.environ['PATH'],LOCAL_WORK=str(root/'local'),REMOTE_WORK=str(root/'remote'))
            expected=source_generation(root/'remote')['generation']
            r=subprocess.run(['bash','-c',script+'\nap3_sync_code'],env=env,capture_output=True,text=True,timeout=20)
            self.assertEqual(r.returncode,0,r.stdout+r.stderr)
            pointer=json.loads((root/'local/codex-tasks/.ap3-current.json').read_text())
            self.assertEqual(pointer['generation'],expected)
            self.assertTrue((pinned(root/'local')/'baloot-autopilot3/sup/code_generation.py').is_file())

if __name__=='__main__':unittest.main()
