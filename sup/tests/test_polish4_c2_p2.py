import importlib.util,json,os,subprocess,sys,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
SUP=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SUP))
def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(spec);sys.modules[name]=m;spec.loader.exec_module(m);return m
class CrossRowP2(unittest.TestCase):
    def test_G050_bound_producer_cannot_be_spoofed(self):
        from required_checks import matches
        row=['evil / test','completed','success','',json.dumps(dict(app_id=9,check_id=1))]
        self.assertFalse(matches(row,dict(context='test',integration_id=7)))
        row[4]=json.dumps(dict(app_id=7,check_id=1));self.assertTrue(matches(row,dict(context='test',integration_id=7)))

    def test_G053_regenerator_cannot_stage_extra_output(self):
        from integration_scope import stage
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);subprocess.run(['git','init','-q',d],check=True);(p/'allowed').write_text('a');(p/'unexpected').write_text('x')
            with self.assertRaises(ValueError):stage(p,['allowed'])
            self.assertEqual(subprocess.check_output(['git','-C',d,'diff','--cached','--name-only']),b'')
            (p/'unexpected').unlink();stage(p,['allowed']);self.assertEqual(subprocess.check_output(['git','-C',d,'diff','--cached','--name-only']),b'allowed\n')

    def test_G055_structured_same_head_grace(self):
        from check_log_status import waiting
        with tempfile.TemporaryDirectory() as d:
            self.assertTrue(waiting(Path(d),7,'a'*40,{'head':'a'*40,'jobs':[{'available':False}]},now=10))
            self.assertFalse(waiting(Path(d),7,'a'*40,{'head':'a'*40,'jobs':[{'available':False}]},now=611))
            self.assertTrue(waiting(Path(d),7,'b'*40,{'head':'b'*40,'jobs':[{'available':False}]},now=611))
            self.assertFalse(waiting(Path(d),7,'b'*40,{'head':'a'*40,'jobs':[{'available':False}]},now=611))

    def test_G059_scope_amendment_exact_packet_identity(self):
        from packet_amendment import resolve
        from plan_records import sha
        raw=b'TASK_CODE: T\nEXPECTED_FILES: a.py\n';payload={'kind':'PACKET_SCOPE_AMENDMENT','pr':7,'task_code':'T','packet_sha256':sha(raw),'added_paths':['b.py']}
        with self.assertRaises(ValueError):resolve(raw,7,dict(payload,packet_sha256='0'*64),lambda _:True)
        self.assertEqual(resolve(raw,7,payload,lambda _:True),['b.py'])
        with self.assertRaises(ValueError):resolve(raw,7,payload,lambda _:False)

    def test_G060_policy_prose_is_not_modification_target(self):
        from nochange_preflight import cited_paths
        text='1. P2 scripts/fix.py:12: repair this; see AGENTS.md:57 for policy\nSee AGENTS.md:57 and docs/policy.md for policy.\n'
        self.assertEqual(cited_paths(text,Path.cwd()),{'scripts/fix.py'})
        self.assertEqual(cited_paths('## THREAD id (other.py:9)\nSee AGENTS.md:3',Path.cwd()),{'other.py'})

    def test_G064_canonical_task_lease_deduplicates_names(self):
        from task_custody import reserve
        with tempfile.TemporaryDirectory() as d:
            reserve(Path(d),'TASK_CODE: SAME\n',host='khalidWorks',pid=os.getpid())
            with self.assertRaises(ValueError):reserve(Path(d),'TASK_CODE: SAME\n# different filename',host='khalidWorks',pid=os.getpid())

    def test_G065_dead_reservation_preserves_effects_before_requeue(self):
        from task_custody import reserve,reconcile
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);row=reserve(state,'TASK_CODE: TASK\n',host='khalidWorks',pid=os.getpid())
            with patch('task_custody.dead',return_value=True):
                self.assertFalse(reconcile(state,'TASK',lambda _:None));self.assertFalse(reconcile(state,'TASK',lambda _:True))
                self.assertTrue(reconcile(state,'TASK',lambda _:False))
            self.assertEqual((state/'priority-queue'/'00-recovered-TASK.md').read_text(),'TASK_CODE: TASK\n')

    def test_G065_slow_effect_census_does_not_hold_global_claim_mutex(self):
        from task_custody import reserve,reconcile
        from threading import Event,Thread
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);reserve(state,'TASK_CODE: OLD\n','khalidWorks',os.getpid())
            entered=Event();release=Event();finished=[]
            def effects(_):entered.set();release.wait(2);return None
            with patch('task_custody.dead',return_value=True):
                thread=Thread(target=lambda:finished.append(reconcile(state,'OLD',effects)));thread.start()
                try:
                    self.assertTrue(entered.wait(1))
                    started=time.monotonic();reserve(state,'TASK_CODE: OTHER\n','khalidWorks',os.getpid())
                    self.assertLess(time.monotonic()-started,.5)
                finally:release.set();thread.join(3)
            self.assertEqual(finished,[False])

    def test_G066_retry_envelope_preserves_admitted_bytes(self):
        from packet_retry import issue,verify
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);raw=b'TASK_CODE: A\nEXPECTED_FILES: x.py\n';r=issue(state,raw,{'REQUEUED':'1'})
            self.assertEqual(verify(state,raw,r),{'REQUEUED':'1'})
            with self.assertRaises(ValueError):verify(state,raw+b'changed',r)
            r['metadata']['EXPECTED_FILES']='secret';
            with self.assertRaises(ValueError):verify(state,raw,r)

    def test_G067_missing_or_stale_primary_evidence_refused(self):
        from primary_evidence import seal,verify
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'evidence-7.md';p.write_text('')
            with self.assertRaises(ValueError):seal(p,7,'a'*40,'run')
            p.write_text('actual finding');seal(p,7,'a'*40,'run');self.assertTrue(verify(p,7,'a'*40))
            with self.assertRaises(ValueError):verify(p,7,'b'*40)
            p.write_text('changed');
            with self.assertRaises(ValueError):verify(p,7,'a'*40)

    def test_G068_bounded_stage_retains_recovery(self):
        from preparation_stage import run
        with tempfile.TemporaryDirectory() as d:
            state=Path(d)
            self.assertEqual(run(state,'clone',[sys.executable,'-c','import time;time.sleep(5)'],budget=.03),75)
            self.assertEqual(json.loads(next(state.glob('infra-stage-*.json')).read_text())['stage'],'clone')

    def test_G071_squash_pending_is_exact_and_recoverable(self):
        from pending_squash import prepare,complete
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);row=prepare(state,7,'a'*40,'b'*40,'lease','branch','grant')
            self.assertEqual(prepare(state,7,'a'*40,'b'*40,'lease','branch','grant'),row)
            with self.assertRaises(ValueError):prepare(state,7,'a'*40,'c'*40,'lease','branch','grant')
            with self.assertRaises(ValueError):complete(state,7,'c'*40)
            complete(state,7,'b'*40);self.assertEqual(json.loads((state/'pending-squash-7.json').read_text())['phase'],'published')

    def test_G072_unknown_failed_command_cannot_be_exempted(self):
        from failure_census import census
        tap='TAP version 13\n# Subtest: known assertion long enough\nnot ok 1 - known assertion long enough\n  ---\n  failureType: testCodeFailure\n  error: expected true\n  type: test\n  ...\n1..1\n# tests 1\n# suites 0\n# fail 1\n# cancelled 0\n'
        rows=[dict(command='test',exit_code=1,output=tap)]
        self.assertIsNotNone(census(rows));rows.append(dict(command='other',exit_code=2,output='unrecognized failure'))
        self.assertIsNone(census(rows))

    def test_G076_real_shell_wrapper_classification(self):
        dev=Path(os.environ.get('PILOT_TEST_TOOLS_ROOT','/home/khalid/work/devtools4-wt'))/'devtools';sys.path.insert(0,str(dev))
        _server_only=load('c2_speed',dev/'gate_speed.py')._server_only
        from workflow_classification import classify
        from types import SimpleNamespace
        code='node --test scripts/verify-authoritative-example.test.mjs'
        proof=classify(code,Path('.'),Path('.'),{},'/tmp/heavy.sh')
        self.assertTrue(_server_only(SimpleNamespace(argv=['/tmp/heavy.sh','/bin/bash','-c',code],executable_classification=proof)))
        with patch.dict(os.environ,BASH_ENV='/tmp/untrusted-startup'):
            self.assertFalse(_server_only(SimpleNamespace(argv=['/tmp/heavy.sh','/bin/bash','-c',code],executable_classification=proof)))
        self.assertFalse(_server_only(SimpleNamespace(argv=['/bin/bash','-c',code+'; dangerous'],executable_classification=classify(code+'; dangerous',Path('.'),Path('.'),{},'/tmp/heavy.sh'))))

    def test_G079_publication_revalidates_target_at_mutation(self):
        from publication_fence import mutate
        with tempfile.TemporaryDirectory() as d:
            called=[]
            with self.assertRaises(ValueError):mutate(Path(d),7,'a'*40,lambda:'b'*40,lambda:called.append(1))
            self.assertEqual(called,[])
            mutate(Path(d),7,'a'*40,lambda:'a'*40,lambda:called.append(1));self.assertEqual(called,[1])

    def test_G079_competing_claim_defers_during_publication(self):
        from publication_fence import mutate
        with tempfile.TemporaryDirectory() as d:
            result=mutate(Path(d),7,'a'*40,lambda:'a'*40,lambda:subprocess.run(
                ['bash',str(SUP/'claim.sh'),'claim','7','khalidWorks',str(os.getpid())],
                env=dict(os.environ,BALOOT_STATE=d),capture_output=True,timeout=2).returncode)
            self.assertEqual(result,1)
            self.assertFalse((Path(d)/'claimlock-7').exists())

class EntryPointContracts(unittest.TestCase):
    def test_G071_owner_reservation_retains_exact_bundle_until_publication(self):
        from sup.tests.test_polish3_b1_owner import Grants
        from sup.tests.test_polish3_b1_prep import function
        from pending_squash import stage,complete
        import hashlib,shutil
        fixture=Grants();fixture.setUp();self.addCleanup(fixture.doCleanups)
        state=fixture.root/'state';generation='retained-generation'
        (state/'claimlock-7').mkdir();(state/'claimlock-7/generation').write_text(generation)
        fixture.evidence([f'Squash published history for owner/repo #7 head={fixture.head}?'])
        fixture.grant('squash',head=fixture.head)
        shutil.copyfile(SUP/'pending_squash.py',fixture.root/'tools/sup/pending_squash.py')
        result=fixture.git('commit-tree','HEAD^{tree}','-p','HEAD','-m','retained squash')
        fixture.git('update-ref','refs/pilot/pending-squash',result)
        bundle=fixture.root/'work/pending.bundle';fixture.git('bundle','create',str(bundle),'refs/pilot/pending-squash')
        digest=stage(state,7,generation,bundle.read_bytes())
        args=f'\nowner_grant squash 7 {fixture.head} 1 {result} work {digest}'
        env=dict(BALOOT_OWNER_LEDGER=str(state/'ledger'),OWNER_CHAIN=str(state/'chain'),CLAIM_GENERATION=generation)
        p=fixture.sh(function('owner_grant')+args,**env);self.assertEqual(p.returncode,0,p.stderr)
        pending=json.loads((state/'pending-squash-7.json').read_text())
        self.assertEqual((pending['result'],pending['phase']),(result,'pending'))
        self.assertEqual(pending['bundle']['sha256'],hashlib.sha256(bundle.read_bytes()).hexdigest())
        self.assertTrue((state/'squash-7').exists())
        self.assertEqual(fixture.sh(function('owner_grant')+args,**env).returncode,0)
        with self.assertRaises(ValueError):complete(state,7,fixture.head,generation)
        self.assertTrue((state/'squash-7').exists())
        complete(state,7,result,generation);self.assertFalse((state/'squash-7').exists())
        self.assertNotEqual(fixture.sh(function('owner_grant')+args,**env).returncode,0)

    def test_G066_hash_preserves_only_verified_retry_authority(self):
        from packet_retry import envelope,unpack,effective
        from plan_records import sha
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);original=b'# task\nTASK_CODE: A\nEXPECTED_FILES: x.py\n'
            result=envelope(state,b'# task\nREQUEUED: 1\nTASK_CODE: A\nEXPECTED_FILES: x.py\n',original)
            self.assertEqual(unpack(state,result)[0],original)
            self.assertIn(b'REQUEUED: 1',effective(state,result))
            retry=envelope(state,result.replace(b'TASK_CODE: A',b'REQUEUED: 2\nTASK_CODE: A'),result)
            self.assertEqual(unpack(state,retry)[0],original)
            self.assertEqual(unpack(state,retry)[1]['REQUEUED'],'2')
            with self.assertRaises(ValueError):envelope(state,result.replace(b'x.py',b'y.py'),original)

    def test_G065_unresolved_custody_protects_run_from_reaper(self):
        from task_custody import reserve,update,protects
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);row=reserve(state,'TASK_CODE: A\n','khalidWorks',os.getpid())
            update(state,'A',row['generation'],phase='recovery-required',run='/tmp/retained-run')
            self.assertTrue(protects(state,'/tmp/retained-run'))
            update(state,'A',row['generation'],phase='released')
            self.assertFalse(protects(state,'/tmp/retained-run'))

    def test_G076_discovery_classifies_actual_wrapped_workflow_lane(self):
        dev=Path(os.environ.get('PILOT_TEST_TOOLS_ROOT','/home/khalid/work/devtools4-wt'))/'devtools'
        sys.path.insert(0,str(dev));gate=load('c2_discovery_gate',dev/'gate.py');speed=load('c2_discovery_speed',dev/'gate_speed.py')
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/'scripts').mkdir();(root/'scripts/verify-authoritative-example.test.mjs').write_text('// fixture')
            command='node --test scripts/verify-authoritative-example.test.mjs';workflow=root/'ci.yml'
            workflow.write_text('jobs:\n  governance-validators:\n    steps:\n      - name: Mutation test\n        run: '+command+'\n')
            specs=gate.workflow_specs(root,workflow,[SimpleNamespace(job='governance-validators',name='Mutation test',command=command)],'a'*40,'b'*40,Path('/tmp/heavy.sh'))
            self.assertEqual(specs[0].argv[0],'/tmp/heavy.sh')
            self.assertEqual(speed.area_skip(specs,['docs/guide.md'],None),1)
            specs[0].not_applicable=None;specs[0].argv[-1]+='; touch unapproved'
            self.assertEqual(speed.area_skip(specs,['docs/guide.md'],None),0)

    def test_G053_real_premerge_refuses_unexpected_generator_before_commit(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            env=dict(os.environ,GIT_AUTHOR_NAME='fixture',GIT_AUTHOR_EMAIL='fixture@example.invalid',GIT_COMMITTER_NAME='fixture',GIT_COMMITTER_EMAIL='fixture@example.invalid',INTEGRATION_SCOPE='["source.py"]')
            def git(*args):return subprocess.check_output(['git','-C',d,*args],env=env,text=True).strip()
            git('init','-q');(root/'scripts').mkdir();(root/'source.py').write_text('base\n')
            (root/'scripts/generate_state_machine_proof_counts.py').write_text('from pathlib import Path\nPath("outside.py").write_text("unexpected")\n')
            git('add','.');git('commit','-qm','base');git('branch','topic')
            (root/'main.py').write_text('main');git('add','.');git('commit','-qm','main');git('update-ref','refs/remotes/origin/main','HEAD')
            git('checkout','-q','topic');old=git('rev-parse','HEAD')
            result=subprocess.run(['bash','-c','source "$1"; premerge_main','_',str(SUP.parent/'premerge.sh')],cwd=root,env=env,capture_output=True,text=True)
            self.assertNotEqual(result.returncode,0,result.stdout+result.stderr)
            self.assertEqual(git('rev-parse','HEAD'),old)
            self.assertNotIn('outside.py',git('diff','--cached','--name-only').splitlines())

    def test_G066_real_admission_enforces_authenticated_waits(self):
        from packet_retry import envelope
        from sup.tests.test_polish3_b1_prep import function
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);packet=state/'task.md';raw=b'# task\nTASK_CODE: TASK\nEXPECTED_FILES: source.py\n'
            packet.write_bytes(envelope(state,b'# task\nGATE-MERGED: 7\nTASK_CODE: TASK\nEXPECTED_FILES: source.py\n',raw))
            script=function('packet_admit')+'''
S=$1; D=$2; R=fixture; SLOT=1; DED=""; A1_CAP=4
# The complete open task census is empty; prerequisite PR #7 remains OPEN.
gh(){ if [[ "$*" == *"--json title,body,headRefName"* ]]; then echo '[]'; else echo OPEN; fi; }
packet_admit "$S/task.md"
'''
            result=subprocess.run(['bash','-c',script,'_',str(state),str(SUP.parent)],capture_output=True,text=True)
            self.assertNotEqual(result.returncode,0,result.stdout+result.stderr)
            self.assertNotIn('command not found',result.stderr)
