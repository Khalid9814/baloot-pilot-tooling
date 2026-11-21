"""Hosted creation provenance, real gh subprocess/claims, restart and first repair."""
import copy
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from sup.tests import repair_creation_fixture as provider
from sup.tests import repair_credit_fixture as credit
from sup.tests.repair_round_fixture import transact
import task_custody
from repair_lifecycle import creation, creation_records


class Creation(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.state=self.root/'baloot-state';self.state.mkdir()
        self.packet='TASK_CODE: TASK-7\nMEASURED_BASE: '+'b'*40+'\n'
        lease=task_custody.reserve(self.state,self.packet,'khalidWorks',os.getpid())
        task_custody.update(self.state,'TASK-7',lease['generation'],phase='branching')
        self.request=dict(task_code='TASK-7',task_generation=lease['generation'],
            packet_sha256=hashlib.sha256(self.packet.encode()).hexdigest(),host=lease['host'],
            pid=lease['identity']['pid'],boot=lease['identity']['boot'],created=lease['identity']['created'],
            repo='Khalid9814/baloot-platform',branch=lease['branch'],head='a'*40,base='main',
            title='fix: (TASK-7) private fixture',body='Full private body\n\nretained paragraph\n',
            labels=['autopilot','autopilot:preparing','autopilot:priority'])
        cache=patch.object(creation.transport,'cache_path',return_value=self.root/'ghcache')
        cache.start();self.addCleanup(cache.stop)
        self.env=provider.install(self.root,self.state,request=self.request)
        self.env['BALOOT_HOST']='khalidWorks';self.env['BALOOT2_SHADOW']='0'
        self.environ=patch.dict(os.environ,self.env);self.environ.start();self.addCleanup(self.environ.stop)

    def create(self):return creation.create(self.state,self.request)
    def journal(self):return creation_records.path(self.state,self.request)
    def row(self):return json.loads((self.state/'pr-lifecycle-7.json').read_text())
    def posts(self):return [x for x in provider.calls(self.root) if x[:2]==['pr','create']]
    def files(self):
        return {str(p.relative_to(self.state)):p.read_bytes() for p in self.state.rglob('*') if p.is_file()}
    def rpc(self,lease,op,**payload):
        return transact(self.state,7,op,lease=lease,signature=json.dumps(payload).encode().hex())

    def test_actual_create_get_claim_zero_first_repair_and_replay_preserves_charge(self):
        result=self.create();self.assertEqual(result['url'],'https://github.com/Khalid9814/baloot-platform/pull/7')
        self.assertEqual(len(self.posts()),1);self.assertTrue(creation.ready(self.state,7))
        row=self.row();self.assertEqual(row['rounds']['baseline'],0);self.assertEqual(row['rounds']['attempts'],[])
        self.assertEqual(row['rounds']['adoption']['legacy_anchor'],dict(incident='',checkpoint=0,spent=0))
        self.assertEqual(row['rounds']['adoption']['creation_receipt'],result['creation_receipt'])
        self.assertFalse((self.state/'claimlock-7').exists())
        credit.install(self.root);lease=credit.claim(self.root)
        try:
            attempt=self.rpc(lease,'round-reserve',head='a'*40,inputs_sha256='b'*64,guidance_sha256='-')['round_receipt']['attempt']
            self.assertTrue(self.rpc(lease,'round-step',attempt=attempt,head='a'*40,prompt_sha256='b'*64,
                                    guidance_sha256='-',flow='prep-fix',ordinal=1)['round_receipt']['launch'])
            self.rpc(lease,'round-complete',attempt=attempt,head='a'*40,status='completed')
        finally:credit.release(self.root,lease)
        before=(self.state/'pr-lifecycle-7.json').read_bytes()
        self.assertEqual(self.create(),result);self.assertEqual(len(self.posts()),1)
        self.assertEqual((self.state/'pr-lifecycle-7.json').read_bytes(),before)
        self.assertEqual((self.state/'fixcount-7').read_text(),'1\n')

    def test_lost_actual_create_response_never_uses_lookup_to_initialize_or_repost(self):
        with patch.dict(os.environ,CREATION_FIXTURE_FAULT='lost-response'):
            with self.assertRaisesRegex(ValueError,'did not prove success'):self.create()
        self.assertTrue((self.root/'provider-pr.json').exists());self.assertEqual(len(self.posts()),1)
        with self.assertRaisesRegex(ValueError,'outcome unproved'):self.create()
        self.assertEqual(len(self.posts()),1);self.assertFalse(creation.ready(self.state,7))
        self.assertFalse((self.state/'pr-lifecycle-7.json').exists())

    def test_before_send_crash_retains_intent_without_guessing_that_no_post_occurred(self):
        with patch.object(creation.transport,'create',side_effect=SystemExit('before command')):
            with self.assertRaises(SystemExit):self.create()
        with self.assertRaisesRegex(ValueError,'outcome unproved'):self.create()
        self.assertEqual(self.posts(),[]);self.assertFalse(creation.ready(self.state,7))

    def test_crash_after_command_before_receipt_never_post_again(self):
        real=creation.records.save
        def fail(path,row):
            if row.get('phase')=='created':raise SystemExit('receipt save interrupted')
            return real(path,row)
        with patch.object(creation.records,'save',side_effect=fail):
            with self.assertRaises(SystemExit):self.create()
        self.assertTrue((self.root/'provider-pr.json').exists())
        with self.assertRaisesRegex(ValueError,'outcome unproved'):self.create()
        self.assertEqual(len(self.posts()),1);self.assertFalse(creation.ready(self.state,7))

    def test_known_command_receipt_allows_read_retry_without_second_create(self):
        with patch.dict(os.environ,CREATION_FIXTURE_FAULT='get-down'):
            with self.assertRaisesRegex(ValueError,'did not prove success'):self.create()
        self.assertEqual(json.loads(self.journal().read_text())['phase'],'created')
        self.assertTrue(self.create()['creation_receipt']);self.assertEqual(len(self.posts()),1)
        self.assertTrue(creation.ready(self.state,7))

    def test_crash_after_verified_receipt_recovers_before_zero_initialization(self):
        with patch.object(creation,'acquired',side_effect=SystemExit('before actual claim')):
            with self.assertRaises(SystemExit):self.create()
        self.assertEqual(json.loads(self.journal().read_text())['phase'],'verified')
        self.assertFalse(creation.ready(self.state,7));self.create()
        self.assertTrue(creation.ready(self.state,7));self.assertEqual(len(self.posts()),1)

    def test_crash_after_lifecycle_before_projection_or_completion_replays_without_reset(self):
        real=creation.records.save
        def fail(path,row):
            if row.get('phase')=='completed':raise SystemExit('completion receipt interrupted')
            return real(path,row)
        with patch.object(creation.records,'save',side_effect=fail):
            with self.assertRaises(SystemExit):self.create()
        self.assertTrue(creation.ready(self.state,7));before=(self.state/'pr-lifecycle-7.json').read_bytes()
        self.assertFalse((self.state/'claimlock-7').exists());self.create()
        self.assertEqual((self.state/'pr-lifecycle-7.json').read_bytes(),before)
        self.assertEqual(len(self.posts()),1)

    def test_existing_legacy_history_refuses_zero_even_after_actual_create(self):
        for name,raw in [('fixcount-7',b'0\n'),('nochange-real-7',b'2\n'),('ESCALATE-7.handled-x',b'old stop')]:
            with self.subTest(name=name):
                path=self.state/name;path.write_bytes(raw)
                with self.assertRaisesRegex(ValueError,'history requires reviewed adoption'):self.create()
                self.assertEqual(path.read_bytes(),raw);self.assertFalse(creation.ready(self.state,7))
                path.unlink()
        self.create();self.assertEqual(len(self.posts()),1)

    def test_provider_identity_mismatches_never_initialize_zero(self):
        with patch.dict(os.environ,CREATION_FIXTURE_FAULT='get-down'):
            with self.assertRaises(ValueError):self.create()
        path=self.root/'provider-pr.json';original=json.loads(path.read_text())
        mutations=[('state','closed'),('head.sha','f'*40),('head.ref','codex/wrong'),('base.ref','wrong'),
                   ('head.repo.full_name','fork/repo'),('base.repo.full_name','fork/repo')]
        for dotted,value in mutations:
            with self.subTest(field=dotted):
                row=copy.deepcopy(original);target=row;parts=dotted.split('.')
                for key in parts[:-1]:target=target[key]
                target[parts[-1]]=value;path.write_text(json.dumps(row))
                with self.assertRaisesRegex(ValueError,'identity differs'):self.create()
                self.assertFalse(creation.ready(self.state,7));self.assertFalse((self.state/'fixcount-7').exists())
        path.write_text(json.dumps(original));self.create();self.assertEqual(len(self.posts()),1)

    def test_changed_task_generation_packet_holder_or_request_cannot_create(self):
        for field,value in [('task_generation','f'*32),('packet_sha256','f'*64),('pid',os.getpid()+1),
                            ('boot','another-boot'),('created',1),('branch','codex/wrong')]:
            with self.subTest(field=field):
                req=dict(self.request);req[field]=value
                with self.assertRaisesRegex(ValueError,'lease/generation/packet/holder changed'):
                    creation.create(self.state,req)
        self.assertEqual(self.posts(),[])

    def test_task_cas_changes_after_create_keep_positive_receipt_without_initialization(self):
        real=creation.transport.observe
        def mutate(req,pr,state=None):
            observed=real(req,pr,state)
            task_custody.update(self.state,'TASK-7',req['task_generation'],branch='codex/replacement')
            return observed
        with patch.object(creation.transport,'observe',side_effect=mutate):
            with self.assertRaisesRegex(ValueError,'lease/generation/packet/holder changed'):self.create()
        self.assertEqual(json.loads(self.journal().read_text())['phase'],'verified')
        self.assertFalse((self.state/'pr-lifecycle-7.json').exists());self.assertEqual(len(self.posts()),1)

    def test_ready_is_readonly_and_lookup_or_serialized_created_flag_is_insufficient(self):
        (self.state/'fixcount-7').write_text('0\n')
        before=self.files();self.assertFalse(creation.ready(self.state,7));self.assertEqual(self.files(),before)
        req=dict(self.request,created=True)
        with self.assertRaisesRegex(ValueError,'process identity required'):creation.create(self.state,req)
        self.assertEqual(self.posts(),[])

    def test_ready_accepts_actual_explicit_maintenance_adoption_but_not_bare_rounds(self):
        credit.install(self.root);(self.state/'fixcount-7').write_text('3\n');credit.adopt(self.root,3)
        before=self.files();self.assertTrue(creation.ready(self.state,7));self.assertEqual(self.files(),before)
        row=self.row();row['maintenance_proofs']={};(self.state/'pr-lifecycle-7.json').write_text(json.dumps(row))
        self.assertFalse(creation.ready(self.state,7))

    def test_ready_refuses_corrupt_creation_receipt_and_does_not_repair_it(self):
        self.create();path=self.journal();row=json.loads(path.read_text());row['provider_receipt']['identity']['head']='f'*40
        path.write_text(json.dumps(row));before=self.files()
        self.assertFalse(creation.ready(self.state,7));self.assertEqual(self.files(),before)

    def test_completed_receipt_without_ledger_never_recreates_zero(self):
        self.create();(self.state/'pr-lifecycle-7.json').unlink()
        with self.assertRaisesRegex(ValueError,'lost its lifecycle'):self.create()
        self.assertEqual(len(self.posts()),1);self.assertFalse(creation.ready(self.state,7))

    def test_same_generation_different_body_never_posts_again(self):
        self.create();self.request['body']+='changed'
        with self.assertRaisesRegex(ValueError,'intent identity differs'):self.create()
        self.assertEqual(len(self.posts()),1)

    def test_request_path_and_size_boundaries_refuse_before_any_provider_call(self):
        for fields in [dict(task_code='../escape'),dict(title='x\nnew'),dict(body='x'*(256*1024+1)),
                       dict(labels=['autopilot',{}]),dict(branch='--repo'),dict(head='a'*41)]:
            with self.subTest(fields=list(fields)):
                with self.assertRaises(ValueError):creation.create(self.state,dict(self.request,**fields))
        self.assertEqual(self.posts(),[])

    def test_oversized_create_response_retains_unknown_without_repost_or_zero(self):
        with patch.dict(os.environ,CREATION_FIXTURE_FAULT='oversized'):
            with self.assertRaisesRegex(ValueError,'byte limit'):self.create()
        self.assertTrue((self.root/'provider-pr.json').exists())
        with self.assertRaisesRegex(ValueError,'outcome unproved'):self.create()
        self.assertEqual(len(self.posts()),1);self.assertFalse(creation.ready(self.state,7))

    def test_unrelated_pr_history_does_not_block_fresh_creation(self):
        (self.state/'ESCALATE-70').write_text('unrelated stop retained')
        (self.state/'.owner-consume-17.json').write_text('{}')
        self.create();self.assertTrue(creation.ready(self.state,7))
        self.assertEqual((self.state/'ESCALATE-70').read_text(),'unrelated stop retained')

    def test_remote_head_drift_after_initial_get_and_actual_claim_refuses_zero(self):
        real=creation.acquired
        def acquire(state,req,pr):
            claim=real(state,req,pr)
            path=self.root/'provider-pr.json';row=json.loads(path.read_text());row['head']['sha']='f'*40
            path.write_text(json.dumps(row));return claim
        with patch.object(creation,'acquired',side_effect=acquire):
            with self.assertRaisesRegex(ValueError,'identity differs'):self.create()
        self.assertFalse((self.state/'claimlock-7').exists())
        self.assertFalse((self.state/'pr-lifecycle-7.json').exists())
        self.assertFalse(creation.ready(self.state,7));self.assertEqual(len(self.posts()),1)

    def test_stale_local_process_identity_is_refused_before_post(self):
        path=self.state/'task-leases/TASK-7.json';row=json.loads(path.read_text())
        row['identity']['boot']='prior-boot';self.request['boot']='prior-boot';path.write_text(json.dumps(row))
        with self.assertRaisesRegex(ValueError,'current task process identity changed'):self.create()
        self.assertEqual(self.posts(),[]);self.assertFalse(creation.ready(self.state,7))

    def test_crash_after_lifecycle_before_projection_preserves_later_first_repair(self):
        real=creation.records.initialize
        def interrupt(*args):
            real(*args);raise SystemExit('after lifecycle before compatibility counter')
        with patch.object(creation.records,'initialize',side_effect=interrupt):
            with self.assertRaises(SystemExit):self.create()
        self.assertTrue(creation.ready(self.state,7));self.assertFalse((self.state/'fixcount-7').exists())
        credit.install(self.root);lease=credit.claim(self.root)
        try:
            attempt=self.rpc(lease,'round-reserve',head='a'*40,inputs_sha256='b'*64,guidance_sha256='-')['round_receipt']['attempt']
            self.rpc(lease,'round-step',attempt=attempt,head='a'*40,prompt_sha256='b'*64,
                     guidance_sha256='-',flow='prep-fix',ordinal=1)
            self.rpc(lease,'round-complete',attempt=attempt,head='a'*40,status='completed')
        finally:credit.release(self.root,lease)
        before=(self.state/'pr-lifecycle-7.json').read_bytes();self.create()
        self.assertEqual((self.state/'pr-lifecycle-7.json').read_bytes(),before)
        self.assertEqual((self.state/'fixcount-7').read_text(),'1\n');self.assertEqual(len(self.posts()),1)

    def test_preview_and_missing_live_optin_refuse_before_intent_or_provider_call(self):
        before=self.files()
        for mode in ('1',None):
            with self.subTest(mode=mode),patch.dict(os.environ):
                if mode is None:os.environ.pop('BALOOT2_SHADOW',None)
                else:os.environ['BALOOT2_SHADOW']=mode
                with self.assertRaisesRegex(ValueError,'disabled in preview'):self.create()
                self.assertEqual(self.files(),before)
        self.assertEqual(self.posts(),[])

    def test_call_accounting_has_metadata_only_and_known_cache_is_invalidated(self):
        cache=self.root/'ghcache';cache.mkdir();(cache/'old-response').write_text('stale')
        self.create();self.assertFalse(cache.exists())
        log=(self.state/'gh-calls.log').read_text()
        self.assertIn('pr create',log);self.assertEqual(log.count('api repos/'),2)
        self.assertNotIn(self.request['title'],log);self.assertNotIn(self.request['body'],log)

    def test_unknown_cache_symlink_is_preserved_and_does_not_post(self):
        target=self.root/'unrelated';target.mkdir();(target/'keep').write_text('retained')
        cache=self.root/'ghcache';cache.symlink_to(target,target_is_directory=True)
        with self.assertRaisesRegex(ValueError,'unsafe shared gh cache'):self.create()
        self.assertTrue(cache.is_symlink());self.assertEqual((target/'keep').read_text(),'retained')
        self.assertEqual(self.posts(),[])

    def test_failed_command_kills_child_pipe_holder_after_leader_has_exited(self):
        import signal
        import sys
        import time
        import psutil
        import subprocess
        actual_popen=subprocess.Popen
        program="""import json,os,sys,time
from pathlib import Path
leader=os.getpid()
child=os.fork()
if child:os._exit(0)
Path(sys.argv[1]).write_text(json.dumps(dict(pid=os.getpid(),group=os.getpgrp())))
while os.getppid()==leader:time.sleep(0.001)
if sys.argv[2]=='overflow':os.write(1,b'x'*8192)
time.sleep(30)
"""
        for mode,reason in [('timeout','timed out'),('overflow','byte limit')]:
            with self.subTest(mode=mode):
                identity=self.root/(mode+'-child.json');started=time.monotonic();groups=[]
                def launch(*args,**kwargs):
                    process=actual_popen(*args,**kwargs);groups.append(process.pid);return process
                try:
                    with patch.object(creation.transport.subprocess,'Popen',side_effect=launch):
                        with self.assertRaisesRegex(ValueError,reason):
                            creation.transport.command([sys.executable,'-c',program,str(identity),mode],
                                                       seconds=0.5,limit=128)
                    self.assertTrue(identity.exists(),'actual child must start before the bounded failure')
                    row=json.loads(identity.read_text())
                    def alive():
                        try:return psutil.Process(row['pid']).status()!=psutil.STATUS_ZOMBIE
                        except psutil.NoSuchProcess:return False
                    deadline=time.monotonic()+1
                    while alive() and time.monotonic()<deadline:time.sleep(0.01)
                    self.assertFalse(alive(),'failed owned command left a child holding the pipe')
                    self.assertLess(time.monotonic()-started,5)
                finally:
                    # Also clean up when run against the old, leaking source.
                    for group in groups:
                        try:os.killpg(group,signal.SIGKILL)
                        except ProcessLookupError:pass

    def test_successful_command_does_not_signal_its_owned_group(self):
        import sys
        with patch.object(creation.transport.os,'killpg',wraps=os.killpg) as signal_group:
            raw=creation.transport.command([sys.executable,'-c','print("complete")'],seconds=1)
        self.assertEqual(raw,b'complete\n')
        signal_group.assert_not_called()

    def test_selector_setup_failures_kill_actual_owned_leader_and_child(self):
        import signal
        import subprocess
        import sys
        import threading
        import time
        import psutil
        actual_popen=subprocess.Popen
        actual_selector=creation.transport.selectors.DefaultSelector
        program="""import json,os,sys,time
from pathlib import Path
identity,opened,release,complete=sys.argv[1:]
child=os.fork()
if child==0:
    with open(identity,'w') as stream:
        Path(opened).touch()
        deadline=time.monotonic()+3
        while not Path(release).exists() and time.monotonic()<deadline:time.sleep(0.01)
        stream.write(json.dumps(dict(pid=os.getpid(),group=os.getpgrp())))
    Path(complete).touch()
time.sleep(30)
"""
        for stage in ('construct','register'):
            with self.subTest(stage=stage):
                identity=self.root/(stage+'-setup-child.json');opened=self.root/(stage+'-opened')
                release=self.root/(stage+'-release');complete=self.root/(stage+'-complete')
                waiting=self.root/(stage+'-waiting');processes=[];selector=actual_selector()
                callback_fired=threading.Event();command_result=[]
                def launch(*args,**kwargs):
                    process=actual_popen(*args,**kwargs);processes.append(process);return process
                def reject(*args,**kwargs):
                    deadline=time.monotonic()+1
                    while not opened.exists() and time.monotonic()<deadline:time.sleep(0.01)
                    self.assertTrue(opened.exists(),'actual owned descendant must open identity before setup fault')
                    self.assertFalse(complete.exists(),'identity completion must follow close')
                    while not complete.exists() and time.monotonic()<deadline:
                        waiting.touch()
                        time.sleep(0.01)
                    self.assertTrue(complete.exists(),'selector setup must wait for completed identity')
                    callback_fired.set()
                    raise OSError('fixture selector setup failure')
                def run_command():
                    try:creation.transport.command([sys.executable,'-c',program,str(identity),
                        str(opened),str(release),str(complete)],seconds=0.5)
                    except BaseException as error:command_result.append(error)
                try:
                    factory=patch.object(creation.transport.selectors,'DefaultSelector',
                        side_effect=reject if stage=='construct' else None,
                        return_value=selector)
                    with patch.object(creation.transport.subprocess,'Popen',side_effect=launch),factory, \
                            patch.object(selector,'register',side_effect=reject):
                        command_thread=threading.Thread(target=run_command)
                        command_thread.start()
                        deadline=time.monotonic()+1
                        while (not opened.exists() or not waiting.exists()) and time.monotonic()<deadline:
                            time.sleep(0.01)
                        self.assertTrue(opened.exists(),'child did not open identity before setup callback')
                        self.assertTrue(waiting.exists(),'callback did not wait for identity completion')
                        self.assertTrue(identity.exists(),'identity path must exist while writer is paused')
                        self.assertFalse(callback_fired.is_set(),'setup callback fired before writer completed')
                        release.touch()
                        command_thread.join(timeout=5)
                        self.assertFalse(command_thread.is_alive(),'selector setup command did not finish')
                    self.assertEqual(len(command_result),1)
                    self.assertIsInstance(command_result[0],OSError)
                    self.assertRegex(str(command_result[0]),'fixture selector setup failure')
                    self.assertEqual(len(processes),1)
                    self.assertIsNotNone(processes[0].poll(),'failed setup did not reap the command leader')
                    if stage=='register':self.assertIsNone(selector.get_map())
                    row=json.loads(identity.read_text())
                    def alive():
                        try:return psutil.Process(row['pid']).status()!=psutil.STATUS_ZOMBIE
                        except psutil.NoSuchProcess:return False
                    deadline=time.monotonic()+1
                    while alive() and time.monotonic()<deadline:time.sleep(0.01)
                    self.assertFalse(alive(),'failed selector setup leaked an owned descendant')
                finally:
                    selector.close()
                    for process in processes:
                        try:os.killpg(process.pid,signal.SIGKILL)
                        except ProcessLookupError:pass
                        process.wait(timeout=1)

    def test_final_get_aging_while_waiting_for_lock_keeps_receipt_without_zero(self):
        from contextlib import contextmanager
        clock=[100.0];observations=[0];final_returned=[False];prior=[];writes=[]
        actual_lock=creation.locked;actual_observe=creation.transport.observe;actual_save=creation.records.save
        def observe(*args,**kwargs):
            result=actual_observe(*args,**kwargs);observations[0]+=1
            if observations[0]==2:
                prior.append(self.journal().read_bytes());final_returned[0]=True
            return result
        @contextmanager
        def delayed_lock(state):
            with actual_lock(state):
                if final_returned[0]:clock[0]+=3
                yield
        def save(path,row):
            if final_returned[0]:writes.append(str(path))
            return actual_save(path,row)
        with patch.object(creation.transport,'observe',side_effect=observe), \
                patch.object(creation,'locked',side_effect=delayed_lock), \
                patch.object(creation,'_monotonic',side_effect=lambda:clock[0]), \
                patch.object(creation.records,'save',side_effect=save):
            with self.assertRaisesRegex(ValueError,'observation expired'):self.create()
        self.assertEqual(observations[0],2)
        self.assertEqual(writes,[],'expired final GET must not publish new journal or lifecycle bytes')
        self.assertEqual(self.journal().read_bytes(),prior[0])
        self.assertEqual(json.loads(prior[0])['phase'],'verified')
        self.assertFalse((self.state/'claimlock-7').exists())
        self.assertFalse((self.state/'pr-lifecycle-7.json').exists())
        self.assertFalse((self.state/'fixcount-7').exists())
        self.assertFalse(creation.ready(self.state,7));self.assertEqual(len(self.posts()),1)
        result=self.create()
        self.assertEqual(result['number'],7);self.assertTrue(creation.ready(self.state,7))
        self.assertEqual((self.state/'fixcount-7').read_text(),'0\n')
        self.assertEqual(len(self.posts()),1,'fresh retry of the known receipt must not POST again')
