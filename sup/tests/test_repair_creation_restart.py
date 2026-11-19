"""Restart recovery cannot borrow the old publisher's process or creation proof."""
import fcntl
import json
import os
from pathlib import Path
import time
import unittest
from unittest.mock import patch
from sup.tests import repair_parent_restart_fixture as fixture
from repair_lifecycle import creation
from repair_lifecycle import creation_recovery as recovery
from resource_lifetime import lock_path


class CreationRestart(unittest.TestCase):
    def setUp(self):
        env_patch = patch.dict(os.environ, {'BALOOT_HOST': 'khalidWorks', 'BALOOT2_SHADOW': '0'})
        env_patch.start()
        self.addCleanup(env_patch.stop)

    def started(self, *, fault='get-down'):
        case=fixture.parent(self);process=fixture.start(case,fault=fault)
        fixture.finish(self,process)
        self.assertEqual(process.returncode,1)
        self.assertEqual((case.row()['status'],case.row()['attempt']),('pending',1))
        self.assertEqual(json.loads(fixture.intent(case).read_bytes())['phase'],
                         'sending' if fault=='lost-response' else 'created')
        self.assertFalse((case.state/'pr-lifecycle-7.json').exists())
        return case,process.pid

    def test_actual_dead_publisher_new_process_recovery_preserves_original_receipt_and_creates_once(self):
        case,oldpid=self.started()
        original=json.loads(fixture.intent(case).read_bytes())
        oldtask=json.loads((case.state/'task-leases/S1.json').read_bytes())
        self.assertEqual(oldtask['identity']['pid'],oldpid)
        result=fixture.recover(case)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertEqual((case.row()['status'],case.row()['attempt']),('bound',2))
        current=json.loads((case.state/'task-leases/S1.json').read_bytes())
        self.assertNotEqual(current['identity']['pid'],oldpid)
        self.assertNotEqual(current['identity']['pid'],os.getpid())
        self.assertEqual(current['generation'],oldtask['generation'])
        self.assertEqual((current['phase'],current['pr']),('bound',7))
        self.assertEqual(len(current['creation_handoffs']),1)
        retained=json.loads(fixture.intent(case).read_bytes())
        for key in ('request','request_sha256','lease','command_receipt'):
            self.assertEqual(retained[key],original[key])
        self.assertEqual(retained['phase'],'completed')
        self.assertEqual(len(fixture.posts(case)),1)
        self.assertTrue(creation.ready(case.state,7))
        ledger=json.loads((case.state/'pr-lifecycle-7.json').read_bytes())
        self.assertEqual((ledger['rounds']['baseline'],ledger['rounds']['attempts']),(0,[]))
        self.assertTrue((case.run/'locks-bound').exists())
        self.assertFalse((case.state/'claimlock-7').exists())
        self.assertEqual((case.state/'authority-reads').read_text().splitlines(),['S1'])

    def test_live_owner_and_inherited_run_consumer_wait_without_publication_or_attempt(self):
        case=fixture.parent(self);process=fixture.start(case,hold=True)
        try:
            deadline=time.monotonic()+30
            while not (case.run/'first-result').exists() and time.monotonic()<deadline:time.sleep(.02)
            self.assertTrue((case.run/'first-result').exists())
            prior=(case.state/'task-leases/S1.json').read_bytes();job=case.job.read_bytes()
            result=fixture.recover(case)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            self.assertIn('no-recoverable-job',result.stdout)
            self.assertEqual((case.state/'task-leases/S1.json').read_bytes(),prior)
            self.assertEqual(case.job.read_bytes(),job)
            self.assertEqual(len(fixture.posts(case)),1)
        finally:
            (case.run/'release-first-owner').touch();fixture.finish(self,process)
        # A surviving publisher/child's actual SH descriptor still blocks the
        # same recovery after the parent is positively dead.
        with lock_path(case.run).open('a') as child:
            fcntl.flock(child,fcntl.LOCK_SH)
            result=fixture.recover(case)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            self.assertIn('no-recoverable-job',result.stdout)
            self.assertEqual((case.state/'task-leases/S1.json').read_bytes(),prior)
            self.assertEqual(case.job.read_bytes(),job)
        self.assertEqual(fixture.recover(case).returncode,0)
        self.assertEqual(case.row()['status'],'bound')

    def test_unknown_prior_outcome_never_transfers_or_bootstraps_on_branch_lookup(self):
        case,_=self.started(fault='lost-response')
        prior=(case.state/'task-leases/S1.json').read_bytes();retained=fixture.intent(case).read_bytes()
        result=fixture.recover(case)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertEqual((case.row()['status'],case.row()['attempt']),('terminal-held',1))
        self.assertEqual((case.state/'task-leases/S1.json').read_bytes(),prior)
        self.assertEqual(fixture.intent(case).read_bytes(),retained)
        self.assertEqual(len(fixture.posts(case)),1)
        self.assertFalse((case.state/'pr-lifecycle-7.json').exists())

    def test_foreign_generation_or_task_binding_never_transfers_or_initializes(self):
        for mode in ('generation','packet','run','pr'):
            with self.subTest(mode=mode):
                case,_=self.started();path=case.state/'task-leases/S1.json';task=json.loads(path.read_bytes())
                if mode=='generation':task['generation']='f'*32
                if mode=='packet':task['packet']+='unrelated task content\n'
                if mode=='run':task['run']=str(case.root/'another-run')
                if mode=='pr':task.update(pr=8,phase='bound')
                path.write_text(json.dumps(task));prior=path.read_bytes()
                result=fixture.recover(case)
                self.assertEqual(result.returncode,0,result.stdout+result.stderr)
                self.assertEqual(case.row()['status'],'terminal-held')
                self.assertEqual(case.row()['attempt'],1)
                self.assertEqual(path.read_bytes(),prior)
                self.assertEqual(len(fixture.posts(case)),1)
                self.assertFalse((case.state/'pr-lifecycle-7.json').exists())

    def test_current_process_fields_without_central_handoff_cannot_resume_original_intent(self):
        import psutil
        case,_=self.started();path=fixture.intent(case);row=json.loads(path.read_bytes())
        retained=path.read_bytes()
        req=dict(row['request'],pid=os.getpid(),created=psutil.Process().create_time(),
                 boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip())
        with patch.dict(os.environ,BALOOT2_SHADOW='0',BALOOT_HOST='khalidWorks'):
            with self.assertRaisesRegex(ValueError,'lease/generation/packet/holder changed'):
                creation.create(case.state,req,existing_pr=7)
        self.assertEqual(path.read_bytes(),retained)
        self.assertEqual(len(fixture.posts(case)),1)
        self.assertFalse((case.state/'pr-lifecycle-7.json').exists())

    def test_live_or_unreadable_pr_publication_custody_preserves_pending_job(self):
        import psutil
        for mode in ('live-publication','unknown-claim'):
            with self.subTest(mode=mode):
                case,_=self.started();task=(case.state/'task-leases/S1.json').read_bytes();job=case.job.read_bytes()
                if mode=='live-publication':
                    saved=dict(pid=os.getpid(),boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),created=psutil.Process().create_time())
                    (case.state/'publication-7.json').write_text(json.dumps(dict(host='khalidWorks',identity=saved)))
                else:(case.state/'claimlock-7').mkdir()
                result=fixture.recover(case)
                self.assertEqual(result.returncode,0,result.stdout+result.stderr)
                self.assertIn('no-recoverable-job',result.stdout)
                self.assertEqual((case.state/'task-leases/S1.json').read_bytes(),task)
                self.assertEqual(case.job.read_bytes(),job)
                self.assertEqual(len(fixture.posts(case)),1)
                self.assertFalse((case.state/'pr-lifecycle-7.json').exists())

        case,_=self.started();task=(case.state/'task-leases/S1.json').read_bytes();job=case.job.read_bytes()
        with patch.object(recovery,'read',side_effect=PermissionError('unreadable publication identity')):
            with self.assertRaisesRegex(recovery.Busy,'custody is unreadable'):
                recovery.no_publisher(case.state,7)
        self.assertEqual((case.state/'task-leases/S1.json').read_bytes(),task)
        self.assertEqual(case.job.read_bytes(),job)
        self.assertEqual(len(fixture.posts(case)),1)

    def test_handoff_rechecks_task_after_authority_and_retains_original_job_after_crash(self):
        case,_=self.started();job=case.row();path=case.state/'task-leases/S1.json';original=json.loads(path.read_bytes())
        changed=dict(original,generation='f'*32);path.write_text(json.dumps(changed))
        with self.assertRaisesRegex(recovery.Busy,'custody changed'):
            recovery.handoff(case.state,job,original,os.getpid())
        self.assertEqual(json.loads(path.read_bytes()),changed)
        path.write_text(json.dumps(original))
        holder=recovery.handoff(case.state,job,original,os.getpid())
        self.assertEqual(case.row()['attempt'],job['attempt'])
        self.assertEqual(case.row()['packet_sha256'],job['packet_sha256'])
        self.assertEqual(json.loads(case.row()['values']['TASK_LEASE_RECORD'])['identity'],holder['identity'])
        self.assertEqual(recovery.handoff(case.state,case.row(),holder,os.getpid()),holder)
        self.assertEqual(len(json.loads(path.read_bytes())['creation_handoffs']),1)
        self.assertEqual(len(fixture.posts(case)),1)

    def test_queued_old_holder_mutations_and_stale_scans_cannot_overwrite_new_custody(self):
        import subprocess
        import task_custody
        case,_=self.started();path=case.state/'task-leases/S1.json';old=json.loads(path.read_bytes())
        oldjob=case.job.read_bytes();oldtask=path.read_bytes()
        holder=recovery.handoff(case.state,case.row(),old,os.getpid())
        target=path.read_bytes();job=case.job.read_bytes()
        commands=[['update','S1',old['generation'],'{"phase":"released"}'],
                  ['initial-start','S1'],['initial-result','S1','1','queued-old-result'],
                  ['initial-done','S1'],['initial-hold','S1','queued-old-hold']]
        for context in ('',json.dumps(recovery.holder_context(old))):
            for command in commands:
                with self.subTest(context=bool(context),operation=command[0]):
                    result=subprocess.run(['python3',str(fixture.SUP/'task_custody.py'),command[0],str(case.state),*command[1:]],
                        env=dict(case.env,TASK_CUSTODY_CONTEXT=context),capture_output=True,text=True,timeout=10)
                    self.assertNotEqual(result.returncode,0)
                    self.assertIn('current Task recovery holder context required',result.stderr)
                    self.assertEqual(path.read_bytes(),target)
                    self.assertEqual(case.job.read_bytes(),job)
        self.assertFalse(task_custody.scan_hold(case.state,case.job,json.loads(oldjob),'late budget scan',oldjob,oldtask))
        self.assertEqual(case.job.read_bytes(),job)
        self.assertEqual(path.read_bytes(),target)
        result=subprocess.run(['python3',str(fixture.SUP/'task_custody.py'),'initial-done',str(case.state),'S1'],
            env=dict(case.env,TASK_CUSTODY_CONTEXT=json.dumps(recovery.holder_context(holder))),
            capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(case.row()['status'],'bound')

    def test_interrupted_handoff_finishes_only_exact_job_target_and_refuses_foreign_bytes(self):
        from repair_lifecycle import creation_records
        from repair_lifecycle.creation import locked
        for mode in ('recover','foreign-job','foreign-task'):
            with self.subTest(mode=mode):
                case,_=self.started();job=case.row();path=case.state/'task-leases/S1.json';old=json.loads(path.read_bytes())
                actual=creation_records.save
                def fault(destination,value):
                    if Path(destination)==case.job:raise OSError('interrupted after retained Task transfer intent')
                    return actual(destination,value)
                with patch.object(creation_records,'save',side_effect=fault):
                    with self.assertRaisesRegex(OSError,'interrupted after'):
                        recovery.handoff(case.state,job,old,os.getpid())
                pending=json.loads(path.read_bytes())
                self.assertIn('creation_transfer',pending)
                self.assertEqual(case.row(),job)
                if mode=='foreign-job':
                    value=case.row();value['attempt']=2;case.job.write_text(json.dumps(value))
                if mode=='foreign-task':
                    value=json.loads(path.read_bytes());value['phase']='released';path.write_text(json.dumps(value))
                before=(path.read_bytes(),case.job.read_bytes())
                with locked(case.state):
                    if mode=='recover':
                        result=recovery.settle(case.state,'S1')
                        self.assertNotIn('creation_transfer',result)
                        self.assertEqual(result['identity']['pid'],os.getpid())
                        self.assertEqual(case.row(),pending['creation_transfer']['job_after'])
                        self.assertEqual(recovery.settle(case.state,'S1'),result)
                    else:
                        with self.assertRaisesRegex(ValueError,'changed'):
                            recovery.settle(case.state,'S1')
                        self.assertEqual((path.read_bytes(),case.job.read_bytes()),before)
                self.assertEqual(len(fixture.posts(case)),1)
                self.assertFalse((case.state/'pr-lifecycle-7.json').exists())

    def test_dead_owner_with_actual_surviving_child_shared_descriptor_cannot_handoff(self):
        import psutil
        case=fixture.parent(self);process=fixture.start(case,orphan=True)
        try:
            fixture.finish(self,process)
            child=int((case.run/'child.pid').read_text())
            self.assertTrue(psutil.pid_exists(child))
            # Make a fetch observably mutate refs if it occurs before EX. Only
            # the bare fixture origin changes; the busy run remains untouched.
            import subprocess
            subprocess.run(['git','-C',str(case.root/'origin.git'),'fetch','-q',str(case.repo),'HEAD:refs/heads/main'],check=True)
            index=(case.repo/'.git/index').read_bytes()
            ref=case.git('rev-parse','refs/remotes/origin/main')
            self.assertNotEqual(ref,case.git('rev-parse','HEAD'))
            locks=case.state/'fixture-plan-locks';locks.mkdir();(locks/'owned').write_bytes(b'retained lock')
            before_locks={p.name:p.read_bytes() for p in locks.iterdir()}
            self.assertFalse((case.state/'authority-reads').exists())
            legacy_env=dict(case.env);legacy_env.pop('TASK_RECOVERY_PID',None)
            legacy=subprocess.run(['python3',str(fixture.SUP/'task_custody.py'),'initial-next',str(case.state),'1'],
                                  env=legacy_env,capture_output=True,text=True,timeout=10)
            self.assertNotEqual(legacy.returncode,0)
            self.assertIn('current process context before effects',legacy.stderr)
            self.assertEqual((case.repo/'.git/index').read_bytes(),index)
            self.assertEqual(case.git('rev-parse','refs/remotes/origin/main'),ref)
            self.assertEqual({p.name:p.read_bytes() for p in locks.iterdir()},before_locks)
            self.assertFalse((case.state/'authority-reads').exists())
            task=(case.state/'task-leases/S1.json').read_bytes();job=case.job.read_bytes()
            result=fixture.recover(case)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            self.assertIn('no-recoverable-job',result.stdout)
            self.assertEqual((case.state/'task-leases/S1.json').read_bytes(),task)
            self.assertEqual(case.job.read_bytes(),job)
            self.assertFalse((case.state/'pr-lifecycle-7.json').exists())
            self.assertEqual((case.repo/'.git/index').read_bytes(),index)
            self.assertEqual(case.git('rev-parse','refs/remotes/origin/main'),ref)
            self.assertEqual({p.name:p.read_bytes() for p in locks.iterdir()},before_locks)
            self.assertFalse((case.state/'authority-reads').exists())
        finally:
            (case.run/'release-child').touch()
            if process.poll() is None:fixture.finish(self,process)
        deadline=time.monotonic()+5
        while time.monotonic()<deadline:
            try:
                if psutil.Process(child).status()==psutil.STATUS_ZOMBIE:break
            except psutil.NoSuchProcess:break
            time.sleep(.02)
        result=fixture.recover(case)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertEqual(case.row()['status'],'bound')
        self.assertEqual(len(fixture.posts(case)),1)

    def test_new_process_recovery_still_refuses_changed_remote_head_without_zero(self):
        case,_=self.started();path=fixture.intent(case);original=json.loads(path.read_bytes())
        remote=case.root/'provider-pr.json';row=json.loads(remote.read_bytes())
        row['head']['sha']='f'*40;remote.write_text(json.dumps(row))
        result=fixture.recover(case)
        self.assertNotEqual(result.returncode,0)
        self.assertIn('PR creation receipt recovery unresolved; no initial handoff',result.stderr)
        # The production caller retains the detailed transport refusal here.
        # Expose that artifact to the original diagnostic assertion; do not
        # replace it with an unrelated upstream/no-handoff error.
        result.stderr += (case.run/'pr-create.err').read_text()
        self.assertIn('identity differs',result.stderr)
        self.assertEqual((case.row()['status'],case.row()['attempt']),('pending',2))
        self.assertFalse((case.state/'pr-lifecycle-7.json').exists())
        retained=json.loads(path.read_bytes())
        for key in ('request','lease','command_receipt'):self.assertEqual(retained[key],original[key])
        self.assertEqual(len(fixture.posts(case)),1)
