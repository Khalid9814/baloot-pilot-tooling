"""Task authority depends on protected live custody, never copied JSON/seals."""
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
import unittest
from unittest.mock import patch
import psutil

SUP=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SUP))
from health_parts import merge_probe_task as tasks,merge_probe_context as observer
from sup.tests import merge_probe_task_fixture as fixture


class TaskCustody(fixture.HostFixture,unittest.TestCase):
    def test_actual_publish_consume_recheck_and_revocation(self):
        self.pr['head']['sha']='a'*40  # Product head is not CANDIDATE_SHA/tooling source.
        with tasks.publish_task() as task:
            raw,value=tasks.read_descriptor(task.descriptor)
            self.assertEqual(value['purpose'],'merge-readonly-probe')
            self.assertEqual(value['source']['trusted_base'],self.base)
            self.assertEqual(value['source']['tooling_commit'],self.head)
            self.assertEqual(value['observation']['binding']['head'],self.pr['head']['sha'])
            self.assertEqual(task.check(),value['observation'])
            self.assertIs(task.consume(),task)
            with self.assertRaisesRegex(ValueError,'already consumed'):task.consume()
            descriptor=os.dup(task.descriptor);lease=os.dup(task.lease)
        try:
            with self.assertRaises((OSError,ValueError)):tasks.Task(descriptor,lease).check()
        finally:os.close(descriptor);os.close(lease)
        self.assertEqual(json.loads((self.state/'.merge-probe-task.lock').read_bytes())['phase'],'revoked')

    def test_copied_json_boolean_context_and_new_sealed_fd_are_not_authority(self):
        with tasks.publish_task() as task:
            raw,value=tasks.read_descriptor(task.descriptor)
            for fake in (value,{'reviewed':True},True,None):
                with self.subTest(fake=fake),self.assertRaises(ValueError):observer.observe(fake)
            fd=os.memfd_create('copied-model-task',os.MFD_CLOEXEC|os.MFD_ALLOW_SEALING)
            try:
                os.write(fd,raw);fcntl.fcntl(fd,fcntl.F_ADD_SEALS,tasks.SEALS)
                before=self.api.call_count
                with self.assertRaisesRegex(ValueError,'copied descriptor'):tasks.Task(fd,task.lease).check()
                self.assertEqual(self.api.call_count,before)
            finally:os.close(fd)

    def test_missing_or_changed_current_task_environment_never_uses_head_default(self):
        with tasks.publish_task() as task:
            with patch.dict(os.environ,TRUSTED_PR_BASE=self.head):
                with self.assertRaises(ValueError):task.check()
            with patch.dict(os.environ,CANDIDATE_SHA='f'*40):
                with self.assertRaises(ValueError):task.check()
            base=os.environ.pop('TRUSTED_PR_BASE')
            try:
                with self.assertRaises(KeyError):task.check()
            finally:os.environ['TRUSTED_PR_BASE']=base

    def test_unlanded_copied_entry_and_environment_refuse_before_external_get(self):
        copied=self.root/'copied-task.py';copied.write_bytes((SUP/'health_parts/merge_probe_task.py').read_bytes())
        with patch.object(tasks,'__file__',str(copied)):
            with self.assertRaises(ValueError):
                with tasks.publish_task():self.fail('unlanded task produced')
        self.api.assert_not_called()

    def test_parent_death_and_expiry_refuse_before_get_or_effect(self):
        with tasks.publish_task() as task:
            _,value=tasks.read_descriptor(task.descriptor);before=self.api.call_count
            with patch.object(tasks.psutil,'Process',side_effect=psutil.NoSuchProcess(os.getpid())):
                with self.assertRaises(psutil.NoSuchProcess):task.check()
            with patch.object(tasks.time,'time',return_value=value['expires']):
                with self.assertRaisesRegex(ValueError,'expired'):task.check()
            self.assertEqual(self.api.call_count,before)

    def test_live_lease_replacement_and_unheld_lock_refuse(self):
        with tasks.publish_task() as task:
            path=self.state/'.merge-probe-task.lock';raw=path.read_bytes()
            path.unlink();path.write_bytes(raw)
            with self.assertRaisesRegex(ValueError,'inode replaced'):task.check()
        with tasks.publish_task() as task:
            fcntl.flock(task.lease,fcntl.LOCK_UN)
            with self.assertRaisesRegex(ValueError,'does not hold'):task.check()

    def test_owner_and_head_races_during_real_full_source_verifier_refuse(self):
        import landing
        original=landing.verify_active
        with tasks.publish_task() as task:
            for kind in ('owner','head'):
                calls=0;chain=self.tasks_root/'owner-answers.chain.tsv';saved=chain.read_bytes();head=self.pr['head']['sha']
                def verify(*args,**kwargs):
                    nonlocal calls
                    result=original(*args,**kwargs);calls+=1
                    if calls==3:
                        if kind=='owner':chain.write_bytes(saved+b'bad\n')
                        else:self.pr['head']['sha']='e'*40
                    return result
                try:
                    with self.subTest(kind=kind),patch.object(landing,'verify_active',side_effect=verify),self.assertRaises(ValueError):
                        task.check()
                    self.assertEqual(calls,3)
                finally:chain.write_bytes(saved);self.pr['head']['sha']=head

    def test_source_owner_and_product_head_drift_revoke_same_capability(self):
        with tasks.publish_task() as task:
            changed=self.generation/'unexpected';changed.write_text('changed source')
            with self.assertRaises(ValueError):task.check()
            changed.unlink()
            chain=self.tasks_root/'owner-answers.chain.tsv';raw=chain.read_bytes();chain.write_bytes(raw+b'bad\n')
            with self.assertRaises(ValueError):task.check()
            chain.write_bytes(raw)
            head=self.pr['head']['sha'];self.pr['head']['sha']='e'*40
            with self.assertRaisesRegex(ValueError,'context changed'):task.check()
            self.pr['head']['sha']=head
            self.assertEqual(task.check()['binding']['head'],head)

    def test_agent_or_model_child_does_not_inherit_descriptors(self):
        with tasks.publish_task() as task:
            self.assertFalse(os.get_inheritable(task.descriptor));self.assertFalse(os.get_inheritable(task.lease))
            script='import os,sys\nfor value in sys.argv[1:]:\n try:os.fstat(int(value))\n except OSError:continue\n raise SystemExit("descriptor leaked")\n'
            result=subprocess.run([sys.executable,'-B','-c',script,str(task.descriptor),str(task.lease)],
                                  capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)

    def test_only_explicit_trusted_child_delegation_consumes_the_same_live_lease(self):
        script='''import json,os,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from health_parts import merge_probe_task as tasks,merge_probe_context as observer
import merge_record
generation=Path(sys.argv[2]);package=generation/'baloot-autopilot3/sup/health_parts'
tasks.__file__=str(package/'merge_probe_task.py');observer.__file__=str(package/'merge_probe_context.py')
pr=json.loads(Path(sys.argv[5]).read_text())['pr']
def read(path):
 if path=='pulls/7':return pr
 if path=='branches/main':return {'commit':{'sha':os.environ['TRUSTED_PR_BASE']}}
 raise AssertionError(path)
merge_record.api=read
task=tasks.Task(int(sys.argv[3]),int(sys.argv[4])).consume()
assert task.check()['binding']['head']==pr['head']['sha']
'''
        with tasks.publish_task() as task:
            result=subprocess.run([sys.executable,'-B','-c',script,str(SUP),str(self.generation),
                str(task.descriptor),str(task.lease),str(self.root/'data.json')],
                pass_fds=(task.descriptor,task.lease),capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(task.check()['binding']['head'],self.head)
            with self.assertRaisesRegex(ValueError,'already consumed'):task.consume()

    def test_existing_agent_surface_does_not_mount_supervisor_custody(self):
        import isolation_policy as policy
        config=dict(cwd=str(self.repo),home=str(self.root/'home'),codex_home='/run/fixture-codex',
                    profile='task',ro=[p for p in policy.SYSTEM_TREES if Path(p).exists()],
                    login=[],dependency_trees=[],cli='/unused-no-model')
        config.update(policy.surface(config))
        custody=(self.state,self.tasks_root,self.deployment/'receipts')
        transport=self.root/'custody-probe';transport.mkdir()
        answer=transport/'result';answer.mkdir()
        socket=transport/'socket';socket.touch()
        marker=transport/'empty-start-marker';marker.touch(mode=0o400)
        dynamic={'{socket}':socket,'{answer}':answer,'{marker}':marker}
        # visible() includes namespace-private /tmp, not the host object at
        # that spelling. Inspect the actual host bind sources in both directions.
        for mount in config['mounts']:
            if 'source' not in mount:continue
            source=Path(dynamic.get(mount['source'],mount['source'])).resolve(strict=True)
            for path in custody:
                path=path.resolve(strict=True)
                with self.subTest(source=str(source),custody=str(path)):
                    self.assertFalse(source==path or source in path.parents or path in source.parents)
        self.assertIn('--unshare-all',policy.BWRAP_FLAGS)
        self.assertIn(dict(kind='tmpfs',target='/tmp'),config['mounts'])
        sentinels=[]
        for index,path in enumerate(custody):
            sentinel=path/'private-custody-sentinel';sentinel.write_text('custody-'+str(index))
            sentinels.append(sentinel)
        allowed=self.repo/'agent-visible-sentinel';allowed.write_text('declared task bind')
        host_tmp=os.stat('/tmp')
        probe='''[ "$(/bin/cat -- "$2")" = 'declared task bind' ]
[ "$(/usr/bin/stat -c %s -- "$2")" = 18 ]
inside_tmp=$(/usr/bin/stat -c '%d:%i' /tmp)
[ "$inside_tmp" != "$1" ]
shift 2
for path in "$@"; do
    [ ! -e "$path" ]
    [ ! -L "$path" ]
done
[ -f /run/iso-agent-start ]
[ ! -L /run/iso-agent-start ]
[ ! -s /run/iso-agent-start ]
printf '%s\n' CUSTODY_PRIVATE_OK
'''
        # Same production mount/namespace harness as FilesystemIntegrationTests;
        # replace only its model command with declared-system shell utilities.
        # Python's host shared-library setup is not part of the cleared sandbox.
        cmd=policy.sandbox(config,str(socket),str(answer),[])
        cmd=cmd[:cmd.index('/bin/sh')]+['/bin/sh','-eu','-c',probe,'custody-probe',
            f'{host_tmp.st_dev}:{host_tmp.st_ino}',str(allowed),*map(str,custody),*map(str,sentinels)]
        result=subprocess.run(cmd,capture_output=True,text=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(result.stdout.strip(),'CUSTODY_PRIVATE_OK')
        for index,sentinel in enumerate(sentinels):self.assertEqual(sentinel.read_text(),'custody-'+str(index))

    def test_purpose_cannot_be_promoted_to_staging_or_activation(self):
        with tasks.publish_task() as task:
            raw,value=tasks.read_descriptor(task.descriptor)
            from health_parts.merge_rollout_contract import read_proposal
            with self.assertRaises(ValueError):read_proposal(raw)
            self.assertNotIn('probe_sha256',value);self.assertNotIn('approved',value)

    def test_concurrent_consumers_sharing_lease_can_start_only_once(self):
        rendezvous=threading.Barrier(2);original=tasks.claim_consumption
        def compete(*args):
            rendezvous.wait(timeout=30)
            return original(*args)
        with tasks.publish_task() as task,patch.object(tasks,'claim_consumption',side_effect=compete):
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures=[pool.submit(task.consume) for _ in range(2)]
                results=[]
                for future in futures:
                    try:results.append(future.result(timeout=60))
                    except FileExistsError:results.append('already reserved')
            self.assertEqual(results.count(task),1);self.assertEqual(results.count('already reserved'),1)
            self.assertEqual(len(list(self.state.glob('.merge-probe-consumed-*'))),1)
            self.assertEqual(task.check()['binding']['head'],self.head)

    def test_lease_symlink_fifo_and_ancestor_escape_refuse_before_publish(self):
        path=self.state/'.merge-probe-task.lock';outside=self.root/'outside';outside.write_text('preserve')
        path.symlink_to(outside)
        with self.assertRaises(OSError):
            with tasks.publish_task():self.fail('symlink lease accepted')
        self.assertEqual(outside.read_text(),'preserve');path.unlink();os.mkfifo(path)
        with self.assertRaises(ValueError):
            with tasks.publish_task():self.fail('FIFO lease accepted')


if __name__=='__main__':unittest.main()
