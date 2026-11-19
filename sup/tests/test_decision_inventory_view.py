"""Complete, immutable views of one verified decision inventory generation."""
import base64
import fcntl
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

SUP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SUP))
from decision_inventory import InventoryUnavailable, read_view, reconcile, snapshot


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
        publication_window=threading.Event()
        continue_writer=threading.Event()
        writer_started=threading.Event()
        writer_done=threading.Event()
        result=[]
        import decision_inventory
        original_read_text=Path.read_text
        original_replace=decision_inventory.os.replace

        def pause_after_manifest(path,*args,**kwargs):
            content=original_read_text(path,*args,**kwargs)
            if path == self.state/'decision-inventory.json':
                manifest_captured.set()
                if not continue_reader.wait(5):
                    raise AssertionError('reader capture was not released')
            return content

        def pause_in_publication(source,destination):
            original_replace(source,destination)
            if Path(destination) == self.state/'fix-round-limit':
                publication_window.set()
                if not continue_writer.wait(5):
                    raise AssertionError('writer publication was not released')

        def reader():
            try:result.append(read_view(self.state))
            except Exception as exc:result.append(exc)

        def writer():
            writer_started.set()
            try:reconcile(self.state,new)
            finally:writer_done.set()

        with patch.object(Path,'read_text',pause_after_manifest), patch.object(decision_inventory.os,'replace',pause_in_publication):
            reader_thread=threading.Thread(target=reader,name='inventory-reader')
            writer_thread=threading.Thread(target=writer,name='inventory-writer')
            reader_thread.start()
            self.assertTrue(manifest_captured.wait(2),'reader did not capture the manifest')
            writer_thread.start()
            self.assertTrue(writer_started.wait(2),'publisher did not start')
            try:
                # Without the reader's held flock, reconcile reaches this point
                # after replacing one member, while the reader still has the
                # old manifest. With the lock, publication waits until capture.
                publication_window.wait(0.2)
            finally:
                continue_reader.set()
                continue_writer.set()
                reader_thread.join(5)
                writer_thread.join(5)
        self.assertFalse(reader_thread.is_alive())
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


if __name__=='__main__':unittest.main()
