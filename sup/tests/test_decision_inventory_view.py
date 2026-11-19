"""Complete, immutable views of one verified decision inventory generation."""
import base64
import fcntl
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest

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

    def test_manifest_tampering_and_unlisted_file_refuse(self):
        self.publish({'fix-round-limit':b'5'})
        record=json.loads((self.state/'decision-inventory.json').read_text())
        record['files']['focus-only.txt']=base64.b64encode(b'x').decode()
        (self.state/'decision-inventory.json').write_text(json.dumps(record))
        with self.assertRaises(InventoryUnavailable):read_view(self.state)
        self.publish({'fix-round-limit':b'5'})
        (self.state/'focus-only.txt').write_text('unlisted')
        with self.assertRaises(InventoryUnavailable):read_view(self.state)

    def test_reconcile_and_reader_observe_a_complete_generation(self):
        old=self.publish({'fix-round-limit':b'5','focus-only.txt':b'yes'})
        new={'version':1,'files':{}}
        from decision_inventory import snapshot_digest
        new['generation']=snapshot_digest(new['files'])
        ready=threading.Event()
        result=[]
        with (self.state/'.claimlock.mutex').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            def reader():
                ready.set()
                try:result.append(read_view(self.state))
                except Exception as exc:result.append(exc)
            thread=threading.Thread(target=reader)
            thread.start();ready.wait(2)
            (self.state/'fix-round-limit').write_bytes(b'5')
            fcntl.flock(lock,fcntl.LOCK_UN)
        reconcile(self.state,new)
        thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(len(result),1)
        if isinstance(result[0],InventoryUnavailable):
            self.fail(f'reader observed unavailable inventory: {result[0]}')
        view=result[0]
        self.assertIn(view.generation,(old['generation'],new['generation']))
        self.assertIn(dict(view.inventory),({'fix-round-limit':b'5','focus-only.txt':b'yes'},{}))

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
