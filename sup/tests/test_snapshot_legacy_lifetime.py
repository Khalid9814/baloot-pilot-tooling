"""Legacy snapshots retain referenced, leased, foreign and undecidable files."""
import fcntl
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from sup.tests.test_split_prep_proof import ROOT, SNAP


class LegacyLifetime(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)

    def file(self,name='baloot-snap-old.sh',old=True):
        path=self.root/name;path.write_text('#!/bin/bash\n')
        if old:os.utime(path,(1,1))
        return path

    def sweep(self,refs=()):
        with patch.object(SNAP,'process_references',return_value=refs):
            SNAP.retire_snapshots(self.root)

    def test_only_old_unreferenced_regular_files_are_retired(self):
        old=self.file();young=self.file('baloot-snap-young.sh',False)
        other=self.file('unrelated');held=self.file('baloot-snap-held.sh')
        link=self.root/'baloot-snap-link';link.symlink_to(other)
        self.sweep([b'BALOOT_SNAPSHOT='+os.fsencode(held)+b'\0'])
        self.assertFalse(old.exists())
        for path in (young,other,held,link):self.assertTrue(path.exists())

    def test_inherited_lease_prevents_retirement(self):
        path=self.file()
        with path.open() as lease:
            fcntl.flock(lease,fcntl.LOCK_SH)
            self.sweep();self.assertTrue(path.exists())
        self.sweep();self.assertFalse(path.exists())

    def test_incomplete_inventory_keeps_legacy_files(self):
        path=self.file()
        directory=self.root/'baloot-snap-directory';directory.mkdir()
        (directory/'entry.sh').write_text('immutable fixture\n');os.utime(directory,(1,1))
        def inventory(*args,**kwargs):
            if kwargs.get('require_complete'):raise OSError('procfs unreadable')
            return []
        with patch.object(SNAP,'process_references',side_effect=inventory):
            SNAP.retire_snapshots(self.root)
        self.assertTrue(path.exists())
        self.assertFalse(directory.exists())

    def test_failed_open_keeps_candidate_without_blocking_another(self):
        held=self.file('baloot-snap-unknown');old=self.file()
        original=SNAP.os.open
        def open_path(path,*args,**kwargs):
            if Path(path)==held:raise PermissionError('unknown lease')
            return original(path,*args,**kwargs)
        with patch.object(SNAP.os,'open',side_effect=open_path):self.sweep()
        self.assertTrue(held.exists());self.assertFalse(old.exists())

    def test_foreign_owner_and_replaced_inode_are_retained(self):
        path=self.file();info=path.lstat()
        other=self.file('baloot-snap-other')
        SNAP.retire_legacy_file(path,other.lstat(),[])
        self.assertTrue(path.exists())
        original=Path.lstat
        def lstat(p,*args,**kwargs):
            st=original(p,*args,**kwargs)
            if p==path:
                fields=list(st);fields[4]=os.getuid()+1;return os.stat_result(fields)
            return st
        with patch.object(Path,'lstat',lstat):self.sweep()
        self.assertTrue(path.exists())

    def test_guard_uses_common_retirement_and_holds_file_lease(self):
        source=(ROOT/'sup/snapguard.py').read_text()
        self.assertIn('sup/prep/snapshot.py --retire',source)
        self.assertIn('flock -s "$BALOOT_SNAPSHOT_FD"',source)
        self.assertNotIn('find /tmp -maxdepth 1',source)

    def test_strict_scanner_refuses_each_unreadable_field(self):
        proc=self.root/'proc';process=proc/'123';process.mkdir(parents=True)
        uid=os.getuid();(process/'status').write_text(f'Uid:\t{uid}\t{uid}\t{uid}\t{uid}\n')
        (process/'cmdline').write_bytes(b'sleep\0')
        (process/'environ').write_bytes(b'BALOOT_SNAPSHOT=/tmp/baloot-snap-held\0')
        (process/'cwd').symlink_to(self.root);(process/'fd').mkdir()
        # A descriptor can close between inventory and readlink (including the
        # scanner's own transient /proc/self/fd iterator).
        vanished=process/'fd/9';vanished.symlink_to(self.root/'closed')
        original_link=SNAP.os.readlink
        def readlink(path,*args,**kwargs):
            if Path(path)==vanished:raise FileNotFoundError('closed descriptor')
            return original_link(path,*args,**kwargs)
        with patch.object(SNAP.os,'readlink',readlink):
            self.assertTrue(SNAP.process_references(proc,require_complete=True))
        self.assertTrue(SNAP.process_references(proc,require_complete=True))
        for field in ('cmdline','environ'):
            original=Path.read_bytes
            def read_bytes(path):
                if path==process/field:raise PermissionError('unreadable')
                return original(path)
            with self.subTest(field=field),patch.object(Path,'read_bytes',read_bytes):
                with self.assertRaises(OSError):SNAP.process_references(proc,require_complete=True)
                self.assertTrue(SNAP.process_references(proc))
