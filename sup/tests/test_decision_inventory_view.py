"""Complete, immutable views of one verified decision inventory generation."""
import base64
import fcntl
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

SUP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SUP))
from decision_inventory import InventoryUnavailable, read_view, reconcile, snapshot, publish_current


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
        with self.assertRaises(InventoryUnavailable):read_view(self.state)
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
        from repair_lifecycle import records
        original_read=records.read
        original_flock=fcntl.flock

        def pause_during_member_read(path,*args,**kwargs):
            if path == self.state/'fix-round-limit':
                manifest_captured.set()
                if not continue_reader.wait(5):
                    raise AssertionError('reader member capture was not released')
            return original_read(path,*args,**kwargs)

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

        with patch.object(records,'read',pause_during_member_read), patch.object(fcntl,'flock',track_writer_flock):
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
        with self.assertRaises(InventoryUnavailable):read_view(self.state)
        (self.state/'decision-inventory.json').write_text(json.dumps({'version':1,'files':{},'generation':'bad'}))
        with self.assertRaises(InventoryUnavailable):read_view(self.state)

    def test_fifo_and_oversized_inputs_are_unavailable(self):
        from unittest.mock import call;from repair_lifecycle import records
        os.mkfifo(self.state/'decision-inventory.json')
        with self.assertRaises(InventoryUnavailable):read_view(self.state)
        (self.state/'decision-inventory.json').unlink()
        with patch('decision_inventory.INVENTORY_BYTES',8),patch.object(records,'read',wraps=records.read) as spy:
            (self.state/'decision-inventory.json').write_bytes(b'x'*9)
            with self.assertRaises(InventoryUnavailable):read_view(self.state)
            self.assertIn(call(self.state/'decision-inventory.json',8),spy.call_args_list)
        self.publish({'fix-round-limit':b'5'})
        (self.state/'fix-round-limit').write_bytes(b'x'*5)
        with patch('decision_inventory.DECISION_BYTES',4),patch.object(records,'read',wraps=records.read) as spy:
            with self.assertRaises(InventoryUnavailable):read_view(self.state)
            self.assertIn(call(self.state/'fix-round-limit',4),spy.call_args_list)

    def test_MUTATION_INVENTORY_RECURSION(self):
        nested='['*20000+']'*20000;(self.state/'decision-inventory.json').write_text(nested)
        with self.subTest(site='decision-inventory.json'),self.assertRaisesRegex(InventoryUnavailable,'^invalid decision inventory$'):read_view(self.state)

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

    def test_temporary_light_gate_writer_names_are_not_decisions(self):
        from decision_inventory import PATTERN
        for name in ('github-ci-only-7','github-ci-only-task-7','github-ci-only-task-X'):
            self.assertTrue(PATTERN.fullmatch(name))
        for name in ('github-ci-only-7.tmp','github-ci-only-task-7.tmp'):
            self.assertFalse(PATTERN.fullmatch(name))

    def test_publish_current_holds_lock_through_callback_capture_and_publish(self):
        stages=[]
        def callback():
            stages.append('callback')
            (self.state/'fix-round-limit').write_bytes(b'5')
        from decision_inventory import snapshot_locked
        with patch('decision_inventory.snapshot_locked', wraps=snapshot_locked) as capture:
            record=publish_current(self.state,callback)
        stages.append('published')
        self.assertEqual(stages,['callback','published'])
        self.assertEqual(capture.call_count,1)
        self.assertEqual(read_view(self.state).generation,record['generation'])

    def test_publish_current_empty_and_failure_invalidate_stale_manifest(self):
        publish_current(self.state)
        self.assertEqual(dict(read_view(self.state).inventory),{})
        old=(self.state/'decision-inventory.json').read_bytes()
        def partial():
            (self.state/'fix-round-limit').write_bytes(b'partial')
            raise RuntimeError('stop')
        with self.assertRaisesRegex(RuntimeError,'stop'):
            publish_current(self.state,partial)
        self.assertFalse((self.state/'decision-inventory.json').exists())
        self.assertNotEqual(old,b'')

    def test_publish_failure_does_not_leave_old_generation(self):
        self.publish({'fix-round-limit':b'old'})
        with patch('pr_lifecycle.save',side_effect=OSError('publication failed')):
            with self.assertRaisesRegex(OSError,'publication failed'):
                publish_current(self.state,lambda:(self.state/'fix-round-limit').write_bytes(b'new'))
        self.assertFalse((self.state/'decision-inventory.json').exists())


if __name__=='__main__':unittest.main()
