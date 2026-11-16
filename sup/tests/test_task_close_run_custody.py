"""Hosted real harmless-process/run-lease probes; AUTHORING ONLY, NOT RUN locally.

No physical hostname or locality proof is stubbed. Real child/session,
CWD, inherited descriptors, kernel shared flock and reap reference census are
used. Negative census faults are explicit injected unknown observations.
"""
from contextlib import ExitStack
import copy
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import psutil

SUP=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SUP))
from task_close import run_custody as custody
import resource_lifetime
import reap


class RunCustody(unittest.TestCase):
    def setUp(self):
        self.stack=ExitStack();self.addCleanup(self.stack.close)
        temporary=self.stack.enter_context(tempfile.TemporaryDirectory())
        self.pilot=Path(temporary)/'pilot';self.state=self.pilot/'baloot-state';self.state.mkdir(parents=True)
        self.run=self.pilot/'baloot-runs/prep1.fixture';self.repo=self.run/'repo';self.repo.mkdir(parents=True)
        self.lease=self.stack.enter_context(resource_lifetime.lease(self.run,owner=True))
        self.stack.enter_context(patch.dict(os.environ,BALOOT2_SHADOW='0'))
        self.actor=dict(pid=os.getpid(),boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
                        created=psutil.Process().create_time())
        self.row=dict(task_code='S1',generation='1'*32,packet='TASK_CODE: S1\n',
                      host='khalidWorks',identity=self.actor,run=str(self.run),pr=7)

    def child(self,*,cwd=None,inherit=True,session=True):
        child=subprocess.Popen([sys.executable,'-B','-c','import sys; sys.stdin.buffer.read(1)'],
            cwd=cwd or self.repo,stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
            start_new_session=session,pass_fds=(self.lease.fileno(),) if inherit else ())
        self.stack.callback(self.stop,child)
        return child

    @staticmethod
    def stop(child):
        if child.poll() is None:child.terminate()
        child.wait(timeout=10)
        if child.stdin:child.stdin.close()

    def saved(self,child):
        return dict(pid=child.pid,boot=self.actor['boot'],created=psutil.Process(child.pid).create_time())

    def capture(self,child,**kwargs):
        return custody.capture(self.state,self.row,self.actor,self.saved(child),child.pid,**kwargs)

    def complete(self):
        child=self.child();record=self.capture(child);self.stop(child)
        return record

    def drain(self,record,**kwargs):
        return custody.drained(self.state,[dict(phase='completed',run_custody=record)],
                               idle_actors=[self.actor],current_reader=False,**kwargs)

    def test_capture_derives_actual_owned_run_child_session_and_kernel_sh_descriptor(self):
        child=self.child();value=self.capture(child)
        self.assertEqual(value['run'],str(self.run));self.assertEqual(value['repo'],str(self.repo))
        self.assertEqual(value['publisheridentity'],self.saved(child));self.assertEqual(value['actoridentity'],self.actor)
        self.assertEqual(value['group'],child.pid);self.assertEqual(os.getsid(child.pid),child.pid)
        self.assertEqual(value['resourceinode'],dict(dev=os.fstat(self.lease.fileno()).st_dev,ino=os.fstat(self.lease.fileno()).st_ino))
        stored=self.state/'.task-close/run-custody'/f"{value['id']}.json"
        self.assertEqual(json.loads(stored.read_text()),value)
        self.assertEqual(self.capture(child),value)

    def test_probe_never_unlocks_or_converts_the_existing_shared_lease(self):
        child=self.child();self.capture(child)
        probe=os.open(resource_lifetime.lock_path(self.run),os.O_RDONLY)
        try:
            with self.assertRaises(BlockingIOError):fcntl.flock(probe,fcntl.LOCK_EX|fcntl.LOCK_NB)
        finally:os.close(probe)
        self.assertEqual(custody.inode(resource_lifetime.lock_path(self.run)),
                         dict(dev=os.fstat(self.lease.fileno()).st_dev,ino=os.fstat(self.lease.fileno()).st_ino))

    def test_exported_fd_or_host_environment_cannot_substitute_for_actual_kernel_custody(self):
        child=self.child(inherit=False)
        with patch.dict(os.environ,PILOT_RESOURCE_FDS=str(self.lease.fileno()),BALOOT_HOST='khalidWorks'):
            with self.assertRaisesRegex(ValueError,'kernel shared'):
                self.capture(child)
        real=self.child()
        with patch.dict(os.environ,PILOT_RESOURCE_FDS='999999',BALOOT_HOST='sknana'):
            self.assertEqual(self.capture(real)['host'],'khalidWorks')

    def test_initial_task_run_must_be_exact_but_bound_actor_can_own_a_different_local_run(self):
        child=self.child();row=dict(self.row,run=str(self.pilot/'baloot-runs/original-creator'))
        with self.assertRaisesRegex(ValueError,'initial publisher run differs'):
            custody.capture(self.state,row,self.actor,self.saved(child),child.pid)
        value=custody.capture(self.state,row,self.actor,self.saved(child),child.pid,pr=7)
        self.assertEqual(value['run'],str(self.run));self.assertEqual(value['pr'],7)

    def test_actual_cwd_outside_owned_baloot_run_is_refused_even_with_caller_task_path(self):
        outside=self.pilot/'foreign/repo';outside.mkdir(parents=True)
        child=self.child(cwd=outside)
        with self.assertRaisesRegex(ValueError,'owned run repository'):
            self.capture(child)
        self.assertFalse((self.state/'.task-close/run-custody').exists())

    def test_missing_or_foreign_owner_marker_never_becomes_implicit_ownership(self):
        owner=self.run/'.resource-owner.json';owner.unlink();child=self.child()
        with self.assertRaisesRegex(ValueError,'positive run owner'):
            self.capture(child)
        owner.write_text(json.dumps(dict(version=1,path=str(self.run),uid=os.geteuid()+1)))
        with self.assertRaisesRegex(ValueError,'positive run owner'):
            self.capture(child)

    def test_symlink_repo_or_owner_descendant_is_not_qualified(self):
        owner=self.run/'.resource-owner.json';retained=owner.read_bytes();owner.unlink()
        actual=self.run/'actual-owner';actual.write_bytes(retained);owner.symlink_to(actual)
        child=self.child()
        with self.assertRaises((OSError,ValueError)):self.capture(child)
        owner.unlink();owner.write_bytes(retained)
        self.stop(child);self.repo.rmdir()
        outside=self.pilot/'outside-repo';outside.mkdir();self.repo.symlink_to(outside,target_is_directory=True)
        child=self.child()
        with self.assertRaisesRegex(ValueError,'owned run repository'):self.capture(child)

    def test_publisher_must_be_actual_direct_new_session_child(self):
        child=self.child(session=False)
        with self.assertRaisesRegex(ValueError,'new-session child'):
            custody.capture(self.state,self.row,self.actor,self.saved(child),os.getpgid(child.pid))
        actual=self.child();bad=self.saved(actual);bad['created']+=1
        with self.assertRaisesRegex(ValueError,'identity changed'):
            custody.capture(self.state,self.row,self.actor,bad,actual.pid)

    def test_foreign_or_reused_actor_identity_cannot_capture(self):
        child=self.child();bad=dict(self.actor,created=self.actor['created']+1)
        with self.assertRaisesRegex(ValueError,'identity changed'):
            custody.capture(self.state,self.row,bad,self.saved(child),child.pid)
        value=custody.capture(self.state,self.row,dict(host='sknana',identity=self.actor),self.saved(child),child.pid)
        self.assertEqual(value['host'],'sknana')
        self.assertEqual(value['scope'],'local-only')
        self.assertEqual(value['local_kernel']['stateinode'],custody.inode(self.state,directory=True))

    def test_replaced_resource_lock_inode_cannot_claim_the_old_inherited_fd(self):
        child=self.child();lock=resource_lifetime.lock_path(self.run)
        replacement=lock.with_suffix('.new');replacement.write_bytes(b'');os.replace(replacement,lock)
        with self.assertRaisesRegex(ValueError,'kernel shared'):
            self.capture(child)

    def test_live_publisher_keeps_completed_claim_held_until_real_exit(self):
        child=self.child();record=self.capture(child)
        result=self.drain(record)
        self.assertEqual(result['status'],'held')
        self.assertTrue(any(b.get('pid')==child.pid for b in result['blockers']))
        self.stop(child)
        self.assertEqual(self.drain(record)['status'],'drained')

    def test_alive_idle_creator_with_its_shared_run_lease_can_close_logically(self):
        record=self.complete()
        held=custody.drained(self.state,[record],idle_actors=[],current_reader=False)
        self.assertEqual(held['status'],'held')
        result=self.drain(record)
        self.assertEqual(result['status'],'drained',result)
        self.assertTrue(psutil.pid_exists(self.actor['pid']));self.assertTrue(self.repo.is_dir())
        probe=os.open(resource_lifetime.lock_path(self.run),os.O_RDONLY)
        try:
            with self.assertRaises(BlockingIOError):fcntl.flock(probe,fcntl.LOCK_EX|fcntl.LOCK_NB)
        finally:os.close(probe)

    def test_current_reader_does_not_exempt_an_unadmitted_ancestor_run_reference(self):
        record=self.complete()
        code='''import json,sys
from task_close import run_custody
value=run_custody.drained(sys.argv[1],[json.loads(sys.argv[2])],idle_actors=[],current_reader=True)
print(json.dumps(value))
'''
        result=subprocess.run([sys.executable,'-B','-c',code,str(self.state),json.dumps(record)],
            cwd=self.pilot,env=dict(os.environ,PYTHONPATH=str(SUP)),capture_output=True,text=True,check=True)
        observed=json.loads(result.stdout)
        self.assertEqual(observed['status'],'held')
        self.assertTrue(any(value.get('pid')==os.getpid() for value in observed['blockers']))

    def test_unassociated_descendant_in_a_different_group_holds_complete_run_census(self):
        record=self.complete();escaped=self.child()
        self.assertNotEqual(os.getpgid(escaped.pid),record['group'])
        result=self.drain(record)
        self.assertEqual(result['status'],'held')
        self.assertTrue(any(b.get('pid')==escaped.pid for b in result['blockers']))

    def test_child_with_only_shared_resource_fd_outside_run_still_holds(self):
        record=self.complete();outside=self.pilot/'elsewhere';outside.mkdir()
        escaped=self.child(cwd=outside)
        result=self.drain(record)
        self.assertEqual(result['status'],'held')
        self.assertTrue(any(b.get('pid')==escaped.pid for b in result['blockers']))

    def test_unknown_reference_inventory_is_retained_not_converted_to_absence(self):
        record=self.complete();foreign=self.child();used=reap.used_paths
        def unknown(entries):
            if entries[0][0]==foreign.pid:raise PermissionError('private injected proc reference denial')
            return used(entries)
        with patch.object(reap,'used_paths',side_effect=unknown):result=self.drain(record)
        self.assertEqual(result['status'],'held')
        self.assertTrue(any(b.get('pid')==foreign.pid and b['kind']=='reference-census-unknown' for b in result['blockers']))

    def test_empty_census_or_unregistered_caller_pid_cannot_authorize_drain(self):
        record=self.complete()
        with patch.object(reap,'procs',return_value=[]):
            self.assertEqual(self.drain(record)['status'],'held')
        forged=dict(self.actor,created=self.actor['created']+1)
        result=custody.drained(self.state,[record],idle_actors=[forged],current_reader=False)
        self.assertEqual(result['status'],'held');self.assertIn('never registered',result['reason'])

    def test_remote_or_forged_capture_and_uncertain_publication_do_not_drain(self):
        record=self.complete();forged=copy.deepcopy(record);forged['resourceinode']['ino']+=1
        result=self.drain(forged)
        self.assertEqual(result['status'],'held')
        remote=copy.deepcopy(record);remote['host']='sknana'
        self.assertEqual(self.drain(remote)['status'],'held')
        uncertain=custody.drained(self.state,[dict(phase='uncertain',run_custody=record)],
                                  idle_actors=[self.actor],current_reader=False)
        self.assertEqual(uncertain['status'],'held')

    def test_new_run_inode_does_not_let_old_registry_cover_a_replacement(self):
        record=self.complete();retained=self.run.with_name('retained-old-run')
        self.run.rename(retained);self.repo.mkdir(parents=True)
        (self.run/'.resource-owner.json').write_text(json.dumps(dict(version=1,path=str(self.run),uid=os.geteuid())))
        result=self.drain(record)
        self.assertEqual(result['status'],'held');self.assertIn('inode changed',result['reason'])

    def test_real_capture_needs_no_hostname_or_host_environment_locality_stub(self):
        child=self.child()
        with patch.dict(os.environ,BALOOT_HOST='not-a-host',HOSTNAME='not-a-host'):
            record=self.capture(child)
        self.assertEqual(record['schema'],'task-run-custody/v2')
        self.assertEqual(record['scope'],'local-only')
        self.assertEqual(record['local_kernel'],dict(boot=self.actor['boot'],uid=os.geteuid(),
                         stateinode=custody.inode(self.state,directory=True)))
        self.assertEqual(custody.registered(self.state,record),record)

    def test_snapshot_same_routing_label_and_state_basename_is_not_local_registry(self):
        record=self.complete();foreign=self.pilot/'other-pilot'/self.state.name;foreign.mkdir(parents=True)
        self.assertEqual(foreign.name,self.state.name)
        with self.assertRaisesRegex(ValueError,'actual local state registry'):
            custody.registered(foreign,record)
        # Even a byte-identical imported JSON file cannot change its protected
        # state inode binding. This fixture import never becomes a grant.
        directory=foreign/'.task-close/run-custody';directory.mkdir(parents=True)
        (directory/(record['id']+'.json')).write_text(json.dumps(record))
        with self.assertRaisesRegex(ValueError,'actual local state registry'):
            custody.registered(foreign,record)
        result=custody.drained(foreign,[record],idle_actors=[],current_reader=False)
        self.assertEqual(result['status'],'held')

    def test_unregistered_remote_snapshot_with_this_inode_still_is_not_local_authority(self):
        child=self.child();record=self.capture(child)
        (self.state/'.task-close/run-custody'/(record['id']+'.json')).unlink()
        with self.assertRaisesRegex(ValueError,'code-owned local registry'):
            custody.registered(self.state,record)
        self.assertEqual(self.drain(record)['status'],'held')

    def test_v1_schema_never_falls_back_to_local_v2(self):
        record=self.complete();old=copy.deepcopy(record);old['schema']='task-run-custody/v1'
        with self.assertRaisesRegex(ValueError,'local-only v2'):custody.registered(self.state,old)
        self.assertEqual(self.drain(old)['status'],'held')

    def test_local_registry_state_inode_replacement_is_held(self):
        record=self.complete();old=self.state.with_name('retained-state')
        self.state.rename(old);self.state.mkdir()
        directory=self.state/'.task-close/run-custody';directory.mkdir(parents=True)
        (directory/(record['id']+'.json')).write_text(json.dumps(record))
        with self.assertRaisesRegex(ValueError,'actual local state registry'):
            custody.registered(self.state,record)

    def test_routing_label_never_bypasses_actual_actor_or_shared_descriptor(self):
        child=self.child(inherit=False)
        for host in ('sknana','khalidWorks'):
            with self.subTest(host=host),self.assertRaisesRegex(ValueError,'kernel shared'):
                custody.capture(self.state,self.row,dict(host=host,identity=self.actor),self.saved(child),child.pid)
        child=self.child();bad=dict(self.actor,created=self.actor['created']+1)
        for host in ('sknana','khalidWorks'):
            with self.subTest(host=host),self.assertRaisesRegex(ValueError,'identity changed'):
                custody.capture(self.state,self.row,dict(host=host,identity=bad),self.saved(child),child.pid)

    def test_uid_and_kernel_boot_binding_are_immutable_capture_identity(self):
        record=self.complete()
        for key,value in (('uid',os.geteuid()+1),('boot','other-kernel')):
            forged=copy.deepcopy(record);forged['local_kernel'][key]=value
            with self.subTest(key=key),self.assertRaises(ValueError):custody.registered(self.state,forged)


    def test_shadow_reserves_no_capture_registry(self):
        child=self.child()
        with patch.dict(os.environ,BALOOT2_SHADOW='1'),self.assertRaisesRegex(ValueError,'shadow'):
            self.capture(child)
        self.assertFalse((self.state/'.task-close/run-custody').exists())


if __name__=='__main__':unittest.main()
