"""Complete, immutable views of one verified decision inventory generation."""
import base64
import fcntl
import json
import os
import subprocess
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

SUP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SUP))
from decision_inventory import InventoryUnavailable, capture_view, read_view, reconcile, snapshot
decision_snapshot=snapshot


class DecisionInventoryViewTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state=Path(self.tmp.name)

    def publish(self,files):
        from decision_inventory import PATTERN
        for path in self.state.iterdir():
            if PATTERN.fullmatch(path.name):
                if path.is_dir() and not path.is_symlink():path.rmdir()
                else:path.unlink()
        for name,raw in files.items():
            (self.state/name).write_bytes(raw)
        record={'version':1,'files':{n:base64.b64encode(v).decode() for n,v in files.items()}}
        from decision_inventory import snapshot_digest
        record['generation']=snapshot_digest(record['files'])
        (self.state/'decision-inventory.json').write_text(json.dumps(record))
        return record

    def test_valid_nonempty_and_empty_views_are_verified(self):
        record=self.publish({'fix-round-limit':b'5','focus-only.txt':b'yes'})
        view=read_view(self.state)
        self.assertEqual(view.generation,record['generation'])
        self.assertEqual(dict(view.decisions),{'fix-round-limit':b'5','focus-only.txt':b'yes'})
        self.assertEqual(view.lookup('fix-round-limit'),b'5')
        self.assertFalse(view.is_absent('fix-round-limit'))
        self.assertTrue(view.is_absent('prep-first.txt'))
        empty=self.publish({})
        self.assertEqual(dict(read_view(self.state).inventory),{})
        self.assertNotEqual(empty['generation'],'')
        (self.state/'decision-inventory.json').unlink()
        rebuilt=read_view(self.state)
        self.assertEqual(dict(rebuilt.inventory),{})
        self.assertTrue((self.state/'decision-inventory.json').is_file())
        (self.state/'decision-inventory.json').write_text('{')
        with self.assertRaises(InventoryUnavailable):read_view(self.state)

    def test_every_member_and_entry_type_is_checked(self):
        self.publish({'fix-round-limit':b'5','focus-only.txt':b'yes'})
        (self.state/'focus-only.txt').write_bytes(b'changed')
        with self.assertRaises(InventoryUnavailable):read_view(self.state)
        self.publish({'fix-round-limit':b'5'})
        (self.state/'focus-only.txt').symlink_to(self.state/'fix-round-limit')
        with self.assertRaises(InventoryUnavailable):read_view(self.state)
        (self.state/'focus-only.txt').unlink()
        (self.state/'focus-only.txt').mkdir()
        with self.assertRaises(InventoryUnavailable):read_view(self.state)

    def test_manifest_listed_symlink_with_matching_bytes_is_rejected(self):
        self.publish({'fix-round-limit':b'5','focus-only.txt':b'5'})
        (self.state/'focus-only.txt').unlink()
        (self.state/'focus-only.txt').symlink_to(self.state/'fix-round-limit')
        with self.assertRaises(InventoryUnavailable):read_view(self.state)

    def test_manifest_tampering_and_unlisted_file_refuse(self):
        self.publish({'fix-round-limit':b'5'})
        record=json.loads((self.state/'decision-inventory.json').read_text())
        record['files']['focus-only.txt']=base64.b64encode(b'x').decode()
        (self.state/'decision-inventory.json').write_text(json.dumps(record))
        with self.assertRaises(InventoryUnavailable):read_view(self.state)
        self.publish({'fix-round-limit':b'5'})
        record=json.loads((self.state/'decision-inventory.json').read_text())
        record['generation']='0'*64
        (self.state/'decision-inventory.json').write_text(json.dumps(record))
        with self.assertRaises(InventoryUnavailable):read_view(self.state)
        self.publish({'fix-round-limit':b'5'})
        (self.state/'focus-only.txt').write_text('unlisted')
        with self.assertRaises(InventoryUnavailable):read_view(self.state)

    def test_reconcile_and_reader_observe_a_complete_generation(self):
        old=self.publish({'fix-round-limit':b'5','focus-only.txt':b'yes'})
        from decision_inventory import snapshot_digest
        new_files={'fix-round-limit':b'7','focus-only.txt':b'no'}
        encoded={name:base64.b64encode(raw).decode() for name,raw in new_files.items()}
        new={'version':1,'files':encoded}
        new['generation']=snapshot_digest(new['files'])
        manifest_captured=threading.Event()
        continue_reader=threading.Event()
        writer_lock_attempted=threading.Event()
        writer_lock_acquired=threading.Event()
        writer_done=threading.Event()
        result=[]
        original_read_bytes=Path.read_bytes
        original_flock=fcntl.flock

        def pause_during_member_read(path,*args,**kwargs):
            if path == self.state/'fix-round-limit':
                manifest_captured.set()
                if not continue_reader.wait(5):
                    raise AssertionError('reader member capture was not released')
            return original_read_bytes(path,*args,**kwargs)

        def track_writer_flock(fd,operation):
            is_writer=threading.current_thread().name=='inventory-writer'
            if is_writer and operation==fcntl.LOCK_EX:
                writer_lock_attempted.set()
            result=original_flock(fd,operation)
            if is_writer and operation==fcntl.LOCK_EX:
                writer_lock_acquired.set()
            return result

        def reader():
            try:result.append(read_view(self.state))
            except Exception as exc:result.append(exc)

        def writer():
            try:reconcile(self.state,new)
            finally:writer_done.set()

        with patch.object(Path,'read_bytes',pause_during_member_read), patch.object(fcntl,'flock',track_writer_flock):
            reader_thread=threading.Thread(target=reader,name='inventory-reader')
            reader_thread.start()
            writer_thread=None
            try:
                self.assertTrue(manifest_captured.wait(2),'reader did not reach a member read after parsing the manifest')

                # A third descriptor deterministically proves the reader still
                # owns the mutex while it captures member bytes.
                probe_fd=os.open(self.state/'.claimlock.mutex',os.O_CREAT|os.O_RDWR,0o600)
                with os.fdopen(probe_fd,'a') as probe:
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(probe,fcntl.LOCK_EX|fcntl.LOCK_NB)

                writer_thread=threading.Thread(target=writer,name='inventory-writer')
                writer_thread.start()
                self.assertTrue(writer_lock_attempted.wait(2),'publisher did not attempt the inventory mutex')
                self.assertFalse(writer_lock_acquired.is_set(),'publisher acquired the mutex during reader capture')
            finally:
                continue_reader.set()
                reader_thread.join(5)
                if writer_thread is not None:writer_thread.join(5)
        self.assertFalse(reader_thread.is_alive())
        if writer_thread is not None:
            self.assertFalse(writer_thread.is_alive())
            self.assertTrue(writer_done.is_set())
        self.assertEqual(len(result),1)
        if isinstance(result[0],InventoryUnavailable):
            self.fail(f'reader observed a mixed publication: {result[0]}')
        view=result[0]
        generations={old['generation']: {'fix-round-limit':b'5','focus-only.txt':b'yes'},
                     new['generation']: new_files}
        self.assertIn(view.generation,generations)
        self.assertEqual(dict(view.inventory),generations[view.generation])

    def test_publication_byte_race_is_unavailable(self):
        self.publish({'fix-round-limit':b'5','focus-only.txt':b'yes'})
        (self.state/'focus-only.txt').write_bytes(b'changed')
        with self.assertRaises(InventoryUnavailable):read_view(self.state)

    def test_missing_pull_cannot_become_empty_view(self):
        self.assertEqual(dict(read_view(self.state).inventory),{})
        (self.state/'decision-inventory.json').write_text(json.dumps({'version':1,'files':{},'generation':'bad'}))
        with self.assertRaises(InventoryUnavailable):read_view(self.state)

    def test_unsupported_manifest_version_is_unavailable(self):
        record=self.publish({'fix-round-limit':b'5'})
        record['version']=2
        (self.state/'decision-inventory.json').write_text(json.dumps(record))
        with self.assertRaises(InventoryUnavailable):read_view(self.state)

    def test_returned_state_is_immutable(self):
        self.publish({'fix-round-limit':b'5'})
        view=read_view(self.state)
        with self.assertRaises(TypeError):view.decisions['fix-round-limit']=b'6'
        with self.assertRaises(TypeError):view.inventory['focus-only.txt']=b'x'
        with self.assertRaises(AttributeError):view.generation='changed'

    def test_lookup_and_absence_require_a_validated_generation_and_name(self):
        self.publish({'fix-round-limit':b'5'})
        view=read_view(self.state)
        self.assertIsNone(view.lookup('prep-first.txt'))
        self.assertTrue(view.is_absent('prep-first.txt'))
        for method in (view.lookup,view.is_absent):
            with self.assertRaises(ValueError):method('../secret')
            with self.assertRaises(ValueError):method(None)

    def test_capture_revalidates_the_complete_member_set(self):
        self.publish({'fix-round-limit':b'5'})
        original=Path.iterdir
        state_scans=0
        def add_member_before_revalidation(path):
            nonlocal state_scans
            if path==self.state:
                state_scans+=1
                if state_scans==2:(self.state/'focus-only.txt').write_bytes(b'unlisted')
            return original(path)
        with patch.object(Path,'iterdir',add_member_before_revalidation):
            with self.assertRaisesRegex(InventoryUnavailable,'decision set changed'):
                capture_view(self.state)
        self.assertEqual(state_scans,2)

    def test_capture_rejects_member_replacement_during_its_read(self):
        self.publish({'fix-round-limit':b'5'})
        original=Path.read_bytes
        replaced=False
        def replace_before_read(path):
            nonlocal replaced
            if path==self.state/'fix-round-limit' and not replaced:
                replaced=True
                temporary=self.state/'replacement'
                temporary.write_bytes(b'5')
                os.replace(temporary,path)
            return original(path)
        with patch.object(Path,'read_bytes',replace_before_read):
            with self.assertRaisesRegex(InventoryUnavailable,'changed during capture'):
                capture_view(self.state)
        self.assertTrue(replaced)


class DecisionInventorySnapshotTests(unittest.TestCase):
    def run_snapshot(self,state):
        env=dict(os.environ,PYTHONPATH=str(SUP),BALOOT_HOST='khalidWorks',BALOOT2_SHADOW='')
        return subprocess.run([sys.executable,'-B',str(SUP/'state_generation.py'),'snapshot',str(state)],
                              text=True,capture_output=True,env=env,timeout=10)

    def state(self):
        td=tempfile.TemporaryDirectory();self.addCleanup(td.cleanup)
        root=Path(td.name);(root/'fix-round-limit').write_bytes(b'7')
        return root

    def test_snapshot_decision_and_verified_absence_share_generation(self):
        state=self.state();record=decision_snapshot(state);reconcile(state,record)
        result=self.run_snapshot(state);self.assertEqual(result.returncode,0,result.stderr)
        row=json.loads(result.stdout)
        self.assertEqual(row['decision_generation'],record['generation'])
        self.assertEqual(base64.b64decode(record['files']['fix-round-limit']),b'7')
        self.assertEqual(row['files']['fix-round-limit']['sha256'],__import__('hashlib').sha256(b'7').hexdigest())
        self.assertNotIn('focus-only.txt',row['authority'])
        empty=decision_snapshot(self.state());other=self.state();reconcile(other,empty)
        empty_result=self.run_snapshot(other);self.assertEqual(empty_result.returncode,0,empty_result.stderr)
        self.assertEqual(json.loads(empty_result.stdout)['decision_generation'],empty['generation'])

    def test_snapshot_publishes_missing_inventory_from_current_decisions(self):
        state=self.state();result=self.run_snapshot(state)
        self.assertEqual(result.returncode,0,result.stderr)
        row=json.loads(result.stdout)
        published=json.loads((state/'decision-inventory.json').read_text())
        self.assertEqual(row['decision_generation'],published['generation'])
        self.assertEqual(base64.b64decode(published['files']['fix-round-limit']),b'7')

    def test_snapshot_republishes_present_invalid_inventory_from_sources(self):
        state=self.state();(state/'decision-inventory.json').write_text('{')
        result=self.run_snapshot(state)
        self.assertEqual(result.returncode,0,result.stderr)
        published=json.loads((state/'decision-inventory.json').read_text())
        self.assertEqual(json.loads(result.stdout)['decision_generation'],published['generation'])

    def test_failed_receipt_publishes_missing_inventory_while_mutex_is_held(self):
        state=self.state()
        script=("import sys; from pathlib import Path; sys.path.insert(0, 'sup'); "
                "from sync_result import publish; "
                "row=publish(Path(sys.argv[1]), 'failed', 'a'*64, reason='expected'); "
                "assert row['status']=='failed'; "
                "assert (Path(sys.argv[1])/'decision-inventory.json').is_file()")
        result=subprocess.run([sys.executable,'-B','-c',script,str(state)],
                              cwd=SUP.parent,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                              text=True,timeout=5)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_missing_inventory_without_decisions_is_verified_empty(self):
        state=self.state();(state/'fix-round-limit').unlink()
        result=self.run_snapshot(state);self.assertEqual(result.returncode,0,result.stderr)
        self.assertTrue(json.loads(result.stdout)['decision_generation'])

    def test_snapshot_republishes_unlisted_or_changed_decision_member(self):
        state=self.state();reconcile(state,decision_snapshot(state))
        (state/'focus-only.txt').write_text('unlisted')
        result=self.run_snapshot(state);self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(base64.b64decode(json.loads((state/'decision-inventory.json').read_text())['files']['focus-only.txt']),b'unlisted')
        (state/'focus-only.txt').unlink();(state/'fix-round-limit').write_text('changed')
        result=self.run_snapshot(state);self.assertEqual(result.returncode,0,result.stderr)
        published=json.loads((state/'decision-inventory.json').read_text())
        self.assertEqual(base64.b64decode(published['files']['fix-round-limit']),b'changed')

    def test_snapshot_republishes_valid_stale_inventory_before_reading(self):
        import state_generation
        state=self.state();(state/'owner-continue-1726').write_bytes(b'old grant')
        reconcile(state,decision_snapshot(state))
        previous=json.loads((state/'decision-inventory.json').read_text())
        (state/'owner-continue-1726').write_bytes(b'new grant')
        record=state_generation.snapshot(state,'khalidWorks')
        published=json.loads((state/'decision-inventory.json').read_text())
        self.assertNotEqual(previous['generation'],published['generation'])
        self.assertEqual(record['decision_generation'],published['generation'])
        self.assertEqual(base64.b64decode(published['files']['owner-continue-1726']),b'new grant')
        self.assertIn('decision-inventory.json',record['files'])

    def test_snapshot_decision_and_absence_share_generation_during_reconcile(self):
        state=self.state();reconcile(state,decision_snapshot(state))
        (state/'fix-round-limit').write_text('9');new=decision_snapshot(state)
        entered=threading.Event();release=threading.Event()
        import pr_lifecycle
        original=pr_lifecycle.save
        def pause_save(path,value):
            entered.set()
            if not release.wait(5):raise RuntimeError('writer pause timed out')
            return original(path,value)
        failure=[]
        def writer():
            try:
                with patch.object(pr_lifecycle,'save',pause_save):reconcile(state,new)
            except Exception as exc:failure.append(exc)
        thread=threading.Thread(target=writer);thread.start()
        self.assertTrue(entered.wait(5))
        proc=subprocess.Popen([sys.executable,'-B',str(SUP/'state_generation.py'),'snapshot',str(state)],
                              text=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                              env=dict(os.environ,PYTHONPATH=str(SUP),BALOOT_HOST='sknana',BALOOT2_SHADOW=''))
        try:
            with self.assertRaises(subprocess.TimeoutExpired):proc.communicate(timeout=.1)
        finally:
            release.set();thread.join(5)
        output,error=proc.communicate(timeout=5)
        self.assertFalse(failure,failure)
        self.assertEqual(proc.returncode,0,error)
        row=json.loads(output)
        self.assertEqual(row['decision_generation'],new['generation'])
        self.assertEqual(row['files']['fix-round-limit']['sha256'],__import__('hashlib').sha256(b'9').hexdigest())

    def test_snapshot_uses_one_capture_for_decisions_and_authority(self):
        import decision_inventory
        import state_generation
        state=self.state();(state/'github-ci-only-task-237').write_bytes(b'first')
        first=decision_snapshot(state);reconcile(state,first)
        expected_hash=__import__('hashlib').sha256(b'first').hexdigest()
        capture=decision_inventory.capture_view
        calls=[]
        def change_between_captures(root,**kwargs):
            view=capture(root,**kwargs)
            calls.append(view)
            if len(calls)==1:
                (state/'github-ci-only-task-237').write_bytes(b'second')
                reconcile(state,decision_snapshot(state))
            return view
        with patch.object(decision_inventory,'capture_view',change_between_captures):
            record=state_generation.snapshot(state,'khalidWorks')
        self.assertEqual(len(calls),1,'snapshot must capture its decision view once')
        self.assertEqual(record['decision_generation'],first['generation'])
        self.assertEqual(record['authority']['github-ci-only-task-237']['sha256'],expected_hash)

if __name__=='__main__':unittest.main()
