"""Hosted nonroot retirement of real journal captures; no cleanup permission repair."""
import importlib.util
import os
from pathlib import Path
import stat
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from sup.tests.test_prep_journal import journal

SUP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SUP))
import resource_lifetime as lifetime

SPEC=importlib.util.spec_from_file_location('journal_retirement_reap',SUP/'reap.py')
reap=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(reap)


class JournalRetirement(unittest.TestCase):
    def setUp(self):
        # Qualification runs selftest as the normal GitHub-hosted user, not sudo.
        # A root-only rmtree success must not stand in for this permission proof.
        self.assertNotEqual(os.geteuid(),0,'retirement regression requires the normal hosted user')
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name);self.state=self.root/'baloot-state';self.state.mkdir()
        self.source=self.state/'JOURNAL.md';self.raw=b'2026-11-15 #7 preserved journal bytes\n'
        self.source.write_bytes(self.raw);self.runs=self.root/'baloot-runs';self.runs.mkdir()

    def capture(self,name):
        work=self.runs/name;(work/'repo/.autopilot').mkdir(parents=True)
        token=journal.capture(self.state,work,7)
        capture=work/'supervisor-journal'/token.split(':')[0]
        self.assertEqual(stat.S_IMODE(capture.stat().st_mode),0o700)
        for name in ('JOURNAL.raw','context.md','capture.json'):
            self.assertEqual(stat.S_IMODE((capture/name).stat().st_mode),0o400)
        self.assertEqual(stat.S_IMODE((work/'repo/.autopilot/supervisor-journal.md').stat().st_mode),0o400)
        self.assertEqual((capture/'JOURNAL.raw').read_bytes(),self.raw)
        self.assertIn(b'preserved journal bytes',journal.render(work,token))
        return work,token,capture

    def age(self,work):
        old=time.time()-3*reap.DAY
        for path in [*work.rglob('*'),work]:os.utime(path,(old,old),follow_symlinks=False)

    def test_actual_owned_retire_waits_for_lease_then_removes_readonly_artifacts(self):
        work,token,_=self.capture('prep1.retire')
        with lifetime.lease(work,owner=True):
            self.assertFalse(lifetime.retire(work,lambda path:True,require_owner=True))
            self.assertIn(b'preserved journal bytes',journal.render(work,token))
        lock=lifetime.lock_path(work);identity=lock.stat().st_ino
        self.assertTrue(lifetime.retire(work,lambda path:True,require_owner=True))
        self.assertFalse(work.exists());self.assertEqual(lock.stat().st_ino,identity)
        self.assertEqual(self.source.read_bytes(),self.raw)

    def test_actual_disk_reaper_removes_idle_capture_and_preserves_leased_and_fresh_runs(self):
        old,_,_=self.capture('prep1.old');leased,token,_=self.capture('prep2.leased')
        fresh,_,_=self.capture('prep3.fresh');self.age(old);self.age(leased)
        with lifetime.lease(leased),patch.object(reap,'A',str(self.root)),\
                patch.object(reap,'LOG',str(self.root/'baloot-log.txt')),\
                patch.object(reap,'CLOG',str(self.root/'clean-runs.log')),\
                patch.object(reap,'procs',return_value=[]):
            removed,worktrees=reap.disk(False,runs=str(self.runs),repo=str(self.root/'absent-repo'),ps=[])
        self.assertEqual(removed,[str(old)]);self.assertEqual(worktrees,[])
        self.assertFalse(old.exists());self.assertTrue(leased.is_dir());self.assertTrue(fresh.is_dir())
        self.assertIn(b'preserved journal bytes',journal.render(leased,token))
        self.assertIn(str(old),(self.root/'clean-runs.log').read_text())
        self.assertEqual(self.source.read_bytes(),self.raw)

    def test_owner_writable_directory_never_waives_raw_hash_or_original_token(self):
        work,token,capture=self.capture('prep1.tampered')
        raw=capture/'JOURNAL.raw';raw.unlink();raw.write_bytes(b'replacement');raw.chmod(0o400)
        with self.assertRaisesRegex(ValueError,'raw artifact tampered'):journal.render(work,token)
        self.assertTrue(lifetime.retire(work,lambda path:True))
        self.assertFalse(work.exists());self.assertEqual(self.source.read_bytes(),self.raw)


if __name__=='__main__':unittest.main()
