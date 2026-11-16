"""Hosted-only real GO, escaped child and foreign descriptor drain journeys."""
import copy
import json
import os
import shutil
from pathlib import Path
import subprocess
import sys
import unittest
import psutil
from sup.tests.task_publication_fixture import PublicationFixture


class ConnectedRunDrain(unittest.TestCase):
    def fixture(self):
        f=PublicationFixture(self);f.bind();return f

    def test_original_run_is_observed_before_first_go_without_granting_publication(self):
        f=self.fixture();self.assertEqual(f.rows(),[])
        observed=f.run_code('''import json,sys
from task_close import records,canonical_run
row=records.task(sys.argv[1],'PUB')
value=canonical_run.registered(sys.argv[1],row)
print(json.dumps(dict(id=value['id'],schema=value['schema'],actor=value['actoridentity'],runinode=value['runinode'])))
''')
        self.assertEqual(observed.returncode,0,observed.stderr)
        value=json.loads(observed.stdout)
        self.assertEqual(value['id'],f.task['canonical_run_anchor'])
        self.assertEqual(value['schema'],'task-canonical-run/v1')
        self.assertEqual(value['actor']['pid'],os.getpid())
        self.assertEqual(value['runinode'],dict(dev=f.work.stat().st_dev,ino=f.work.stat().st_ino))
        self.assertFalse((f.state/'.task-close/task-effect-go').exists())
        self.assertEqual(f.drain().returncode,0)

    def test_unregistered_inherited_run_fd_holds_even_before_any_publisher_go(self):
        f=self.fixture();self.assertEqual(f.rows(),[])
        reader=subprocess.Popen([sys.executable,'-B','-c','import sys;sys.stdin.read(1)'],
            stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,text=True,
            cwd='/',pass_fds=f.resource_fds,start_new_session=True)
        f.processes.append(reader)
        held=f.drain();self.assertNotEqual(held.returncode,0)
        self.assertIn('census held',held.stderr)
        self.assertEqual(f.rows(),[])
        self.assertEqual(json.loads(f.task_path().read_bytes())['phase'],'bound')
        reader.communicate('x',timeout=5)
        self.assertEqual(reader.returncode,0)
        resumed=f.drain();self.assertEqual(resumed.returncode,0,resumed.stderr)

    def test_copied_canonical_anchor_and_task_bytes_cannot_localize_another_state_inode(self):
        f=self.fixture();foreign=f.tree.parent/'foreign/baloot-state';shutil.copytree(f.state,foreign)
        self.assertNotEqual(f.state.stat().st_ino,foreign.stat().st_ino)
        result=f.run_code('''import sys
from task_close import records,canonical_run
row=records.task(sys.argv[2],'PUB')
canonical_run.registered(sys.argv[2],row)
''',foreign)
        self.assertNotEqual(result.returncode,0)
        self.assertEqual(f.rows(),[])
        self.assertEqual(f.drain().returncode,0)

    def test_original_run_anchor_cannot_be_transferred_to_another_canonical_host_or_actor(self):
        f=self.fixture();path=f.task_path();original=path.read_bytes()
        probe='''import sys
from task_close import records,canonical_run
row=records.task(sys.argv[1],'PUB')
canonical_run.registered(sys.argv[1],row)
'''
        task=json.loads(original)
        for changes in (dict(host='sknana'),dict(identity=dict(task['identity'],created=task['identity']['created']+1))):
            with self.subTest(changes=changes):
                try:
                    # Refusal-only corruption of the real private canonical row;
                    # retain the original genuine anchor and source observation.
                    path.write_text(json.dumps(dict(task,**changes)))
                    held=f.run_code(probe)
                    self.assertNotEqual(held.returncode,0)
                    self.assertIn('canonical Task host or actor differs',held.stderr)
                    self.assertEqual(f.rows(),[])
                    self.assertFalse((f.state/'.task-close/task-effect-go').exists())
                finally:path.write_bytes(original)
                restored=f.run_code(probe)
                self.assertEqual(restored.returncode,0,restored.stderr)
                self.assertEqual(path.read_bytes(),original)
        self.assertEqual(f.drain().returncode,0)

    def test_caller_cannot_substitute_host_or_actor_in_a_run_registry_read(self):
        f=self.fixture();original=f.task_path().read_bytes()
        for field in ('host','identity'):
            with self.subTest(field=field):
                held=f.run_code('''import sys
from task_close import records,canonical_run
row=records.task(sys.argv[1],'PUB')
if sys.argv[2]=='host':row['host']='sknana'
else:row['identity']=dict(row['identity'],created=row['identity']['created']+1)
canonical_run.registered(sys.argv[1],row)
''',field)
                self.assertNotEqual(held.returncode,0)
                self.assertIn('differs from actual Task custody',held.stderr)
                self.assertEqual(f.task_path().read_bytes(),original)
                self.assertEqual(f.rows(),[])
        self.assertEqual(f.drain().returncode,0)

    @staticmethod
    def save(f,value):
        path=f.state/'task-publications'/f.task['generation']/(value['id']+'.json')
        path.write_text(json.dumps(value)) # Explicit refusal-only corrupted fixture.

    def test_completed_label_cannot_hide_a_real_living_registered_publisher(self):
        f=self.fixture();coordinator=f.launch(bound=True,mode='wait');f.effect()
        original=f.rows()[0];self.save(f,dict(original,phase='completed'))
        held=f.drain()
        self.assertNotEqual(held.returncode,0)
        self.assertIn('live or unknown',held.stderr)
        self.assertEqual(json.loads(f.task_path().read_bytes())['phase'],'bound')
        self.save(f,original);f.release.touch()
        stdout,stderr=coordinator.communicate(timeout=10)
        self.assertEqual(coordinator.returncode,0,stdout+stderr)
        self.assertEqual(f.drain().returncode,0)

    def test_trusted_nested_publisher_reuses_exact_enclosing_go_without_source_locator(self):
        f=self.fixture();coordinator=f.launch(bound=True,mode='nested');effect=f.effect()
        self.assertFalse(effect['source_locator_present'])
        self.assertEqual(effect['record']['phase'],'registered')
        self.assertEqual(effect['record']['run_custody']['publisheridentity']['pid'],effect['pid'])
        f.release.touch();stdout,stderr=coordinator.communicate(timeout=10)
        self.assertEqual(coordinator.returncode,0,stdout+stderr)
        self.assertEqual(f.drain().returncode,0)

    def test_projection_is_a_supported_typed_task_effect(self):
        f=self.fixture();result=f.run(bound=True,kind='projection')
        self.assertEqual(result.returncode,0,result.stderr)
        rows=f.rows();self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['kind'],'projection')
        receipt=json.loads((f.state/'.task-close/task-effect-go'/(rows[0]['id']+'.json')).read_bytes())
        self.assertEqual(receipt['kind'],'projection')
        self.assertEqual(f.drain().returncode,0)

    def test_completed_leader_with_detached_actual_child_holds_the_full_run_census(self):
        f=self.fixture();coordinator=f.launch(bound=True,mode='detach')
        effect=f.effect()
        path=Path(str(f.marker)+'.descendant')
        descendant=f.wait(lambda:json.loads(path.read_bytes()) if path.exists() else None,'detached child')
        stdout,stderr=coordinator.communicate(timeout=10)
        self.assertEqual(coordinator.returncode,0,stdout+stderr)
        self.assertNotEqual(descendant['group'],effect['group'])
        self.assertEqual(f.rows()[0]['phase'],'completed')
        held=f.drain();self.assertNotEqual(held.returncode,0)
        self.assertIn('live or unknown',held.stderr)
        f.release.touch()
        f.wait(lambda:not psutil.pid_exists(descendant['pid']) or
               psutil.Process(descendant['pid']).status()==psutil.STATUS_ZOMBIE,'detached child exit')
        resumed=f.drain();self.assertEqual(resumed.returncode,0,resumed.stderr)

    def test_unregistered_process_holding_actual_run_fd_blocks_completed_receipt(self):
        f=self.fixture();result=f.run(bound=True);self.assertEqual(result.returncode,0,result.stderr)
        child=subprocess.Popen([sys.executable,'-B','-c','import sys; sys.stdin.buffer.read(1)'],
            cwd=f.tree,stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
            start_new_session=True,pass_fds=f.resource_fds)
        try:
            held=f.drain();self.assertNotEqual(held.returncode,0)
            self.assertIn('live or unknown',held.stderr)
        finally:
            child.terminate();child.wait(timeout=10);child.stdin.close()
        resumed=f.drain();self.assertEqual(resumed.returncode,0,resumed.stderr)

    def test_missing_original_go_receipt_cannot_be_replaced_by_a_completed_label(self):
        f=self.fixture();result=f.run(bound=True);self.assertEqual(result.returncode,0,result.stderr)
        row=f.rows()[0];path=f.state/'.task-close/task-effect-go'/(row['id']+'.json')
        retained=path.read_bytes();path.unlink()
        held=f.drain();self.assertNotEqual(held.returncode,0)
        self.assertIn('original code-owned Task GO receipt',held.stderr)
        self.assertEqual(json.loads(f.task_path().read_bytes())['phase'],'bound')
        path.write_bytes(retained)
        resumed=f.drain();self.assertEqual(resumed.returncode,0,resumed.stderr)

    def test_resealed_controller_fd_json_cannot_exempt_a_foreign_or_missing_kernel_fd(self):
        f=self.fixture();result=f.run(bound=True);self.assertEqual(result.returncode,0,result.stderr)
        row=f.rows()[0];changed=copy.deepcopy(row);changed['producer_binding']['source_fd']=999999
        # A matching digest is not authority: actual retained kernel FD must exist.
        from repair_lifecycle.records import digest
        changed['producer_binding_sha256']=digest(changed['producer_binding']);self.save(f,changed)
        held=f.drain();self.assertNotEqual(held.returncode,0)
        self.assertIn('idle GO controller custody',held.stderr)
        self.assertEqual(json.loads(f.task_path().read_bytes())['phase'],'bound')
        self.save(f,row)
        resumed=f.drain();self.assertEqual(resumed.returncode,0,resumed.stderr)

    def refuse_before_go(self):
        f=self.fixture();descriptors=f.env.pop('PILOT_RESOURCE_FDS')
        result=f.run(bound=True)
        self.assertNotEqual(result.returncode,0)
        self.assertFalse(f.marker.exists())
        rows=f.rows();self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['phase'],'refused-before-go')
        self.assertNotIn('run_custody',rows[0])
        path=f.state/'.task-close/task-effect-refused'/(rows[0]['id']+'.json')
        proof=json.loads(path.read_bytes())
        self.assertEqual(proof['schema'],'task-effect-refused-before-go/v1')
        self.assertEqual(proof['publisheridentity']['pid'],rows[0]['identity']['pid'])
        self.assertFalse((f.state/'.task-close/task-effect-go'/(rows[0]['id']+'.json')).exists())
        f.env['PILOT_RESOURCE_FDS']=descriptors
        return f,rows[0],path

    def test_actual_pre_go_resource_refusal_reaps_child_and_retains_exact_replay_proof(self):
        f,row,_=self.refuse_before_go()
        drained=f.drain();self.assertEqual(drained.returncode,0,drained.stderr)
        self.assertEqual(f.rows()[0]['phase'],'refused-before-go')
        self.assertEqual(json.loads(f.task_path().read_bytes())['phase'],'bound')
        result=f.run(bound=True);self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(len(f.rows()),2)
        self.assertTrue(f.marker.exists())
        resumed=f.drain();self.assertEqual(resumed.returncode,0,resumed.stderr)

    def test_missing_retained_pre_go_refusal_is_held_instead_of_inferred_from_absence(self):
        f,_,path=self.refuse_before_go();raw=path.read_bytes();path.unlink()
        held=f.drain();self.assertNotEqual(held.returncode,0)
        self.assertIn('no original GO or retained pre-GO refusal',held.stderr)
        path.write_bytes(raw)
        resumed=f.drain();self.assertEqual(resumed.returncode,0,resumed.stderr)

    def test_original_pre_go_proof_replays_crash_before_phase_publication_without_completed_label(self):
        f,row,_=self.refuse_before_go();before=copy.deepcopy(row)
        before['phase']='registered';before.pop('code');before.pop('refusal_sha256')
        self.save(f,before) # Refusal-only crash window: original actual reaper proof remains.
        resumed=f.drain();self.assertEqual(resumed.returncode,0,resumed.stderr)
        self.assertEqual(f.rows()[0]['phase'],'registered')
        self.assertFalse(f.marker.exists())

    def test_directory_disguised_as_a_resource_lock_cannot_cross_the_child_boundary(self):
        f=self.fixture();directory=f.work/'.resource-lifetimes/source.lock';directory.mkdir(parents=True)
        fd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY)
        try:
            env=dict(f.env,PILOT_RESOURCE_FDS=','.join(map(str,(*f.resource_fds,fd))))
            result=subprocess.run(f.argv(bound=True),cwd=f.work/'repo',env=env,
                pass_fds=(*f.resource_fds,fd),capture_output=True,text=True,timeout=10)
            self.assertNotEqual(result.returncode,0)
            self.assertIn('never source directories',result.stderr)
            self.assertFalse(f.marker.exists())
            self.assertEqual(f.rows(),[])
            self.assertEqual(os.fstat(fd).st_ino,directory.stat().st_ino)
        finally:os.close(fd)
