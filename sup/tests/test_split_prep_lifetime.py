"""Retirement uses private roots and real child processes, never host snapshots."""
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch
from sup.tests.test_split_prep_proof import ROOT, SNAP


class SnapshotLifetime(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def snapshot(self, name='baloot-snap-old', old=True):
        path = self.root/name
        (path/'sup/prep').mkdir(parents=True)
        (path/'prep.sh').write_text('#!/bin/bash\n')
        (path/'sup/prep/module.sh').write_text('echo pinned\n')
        for member in path.rglob('*'):
            member.chmod(0o500 if member.is_dir() else 0o400)
        path.chmod(0o500)
        os.utime(path, (1, 1) if old else (time.time(), time.time()))
        self.addCleanup(self.make_writable, path)
        return path

    @staticmethod
    def make_writable(path):
        if not path.is_dir() or path.is_symlink():
            return
        path.chmod(0o700)
        for member in path.rglob('*'):
            if member.is_dir() and not member.is_symlink():
                member.chmod(0o700)

    def sweep(self, references=()):
        with patch.object(SNAP, 'process_references', return_value=references):
            SNAP.retire_snapshots(self.root)

    def test_old_unreferenced_readonly_removed_young_and_unrelated_kept(self):
        old = self.snapshot()
        young = self.snapshot('baloot-snap-young', old=False)
        unrelated = self.snapshot('other-old')
        self.sweep()
        self.assertFalse(old.exists())
        self.assertTrue(young.exists())
        self.assertTrue(unrelated.exists())

    def test_shared_lease_survives_worker_exit_in_child(self):
        path = self.snapshot()
        # Same read-only descriptor + shared flock as the real entry. Bash exec
        # gives the sleeping child custody; its environment has no snapshot path.
        child = subprocess.Popen(['bash', '-c',
            'exec {PREP_SNAPSHOT_FD}< "$1"; flock -s "$PREP_SNAPSHOT_FD"; echo READY; exec sleep 60',
            '_', str(path)], stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(child.stdout.readline().strip(), 'READY')
            self.sweep()  # deliberately no process-scan protection
            self.assertTrue(path.exists())
        finally:
            child.terminate(); child.wait(timeout=5); child.stdout.close()
        self.sweep()
        self.assertFalse(path.exists())

    def test_exported_snapshot_reference_protects_child_without_lease(self):
        path = self.snapshot()
        old = self.snapshot('baloot-snap-unreferenced')
        child = subprocess.Popen(['sleep', '60'],
            env=dict(os.environ, BALOOT_SNAPSHOT=str(path/'prep.sh'), PREP_SOURCE_ROOT=str(path)))
        try:
            original = Path.read_bytes
            def read_bytes(p):
                if p == Path('/proc')/str(os.getpid())/'environ':
                    raise PermissionError('one unreadable same-UID process')
                return original(p)
            with patch.object(Path, 'read_bytes', read_bytes):
                references = SNAP.process_references()
            self.assertTrue(any(os.fsencode(path) in r for r in references))
            self.sweep(references)
            self.assertTrue(path.exists())
            self.assertFalse(old.exists())
        finally:
            child.terminate(); child.wait(timeout=5)
        self.sweep()
        self.assertFalse(path.exists())

    def test_symlink_and_foreign_entries_ignored(self):
        target = self.snapshot('outside-prefix')
        link = self.root/'baloot-snap-link'; link.symlink_to(target, target_is_directory=True)
        foreign = self.snapshot('baloot-snap-foreign')
        original = Path.lstat
        def lstat(path, *args, **kwargs):
            info = original(path, *args, **kwargs)
            if path == foreign:
                values = list(info); values[4] = os.getuid() + 1
                return os.stat_result(values)
            return info
        with patch.object(Path, 'lstat', lstat):
            self.sweep()
        self.assertTrue(link.is_symlink())
        self.assertTrue(target.exists())
        self.assertTrue(foreign.exists())

    def test_nested_link_and_nested_snapshot_are_not_removed(self):
        path = self.snapshot()
        path.chmod(0o700)
        (path/'link').symlink_to(self.root/'unrelated')
        path.chmod(0o500); os.utime(path, (1, 1))
        nested = self.root/'container'; nested.mkdir()
        (nested/'baloot-snap-nested').mkdir()
        self.sweep()
        self.assertTrue(path.exists())
        self.assertTrue((path/'link').is_symlink())
        self.assertTrue((nested/'baloot-snap-nested').exists())

    def test_partial_removal_without_entry_can_be_retried(self):
        path = self.snapshot()
        path.chmod(0o700); (path/'prep.sh').unlink(); path.chmod(0o500)
        os.utime(path, (1, 1))
        self.sweep()
        self.assertFalse(path.exists())

    def test_unreadable_liveness_or_removal_failure_never_raises(self):
        path = self.snapshot()
        proc, process = self.process_fixture()
        scanner = SNAP.process_references
        original = Path.read_bytes
        def read_bytes(p):
            if p == process/'environ':
                raise PermissionError('unrelated same-UID process')
            return original(p)
        with patch.object(Path, 'read_bytes', read_bytes), \
             patch.object(SNAP, 'process_references', side_effect=lambda: scanner(proc)):
            SNAP.retire_snapshots(self.root)
        self.assertFalse(path.exists())  # no longer merely a no-raise check
        path = self.snapshot()
        with patch.object(SNAP, 'process_references', return_value=[]), \
             patch.object(SNAP.shutil, 'rmtree', side_effect=OSError('denied')):
            SNAP.retire_snapshots(self.root)
        self.assertTrue(path.exists())

    def process_fixture(self):
        proc = self.root/'proc'; process = proc/'123'; process.mkdir(parents=True)
        uid = os.getuid()
        (process/'status').write_text(f'Uid:\t{uid}\t{uid}\t{uid}\t{uid}\n')
        (process/'cmdline').write_bytes(b'sleep\x0060\x00')
        (process/'environ').write_bytes(b'BALOOT_SNAPSHOT=/tmp/baloot-snap-held/prep.sh\x00')
        (process/'fd').mkdir()
        (process/'cwd').symlink_to('/')
        return proc, process

    def test_process_credentials_use_status_and_unreadable_environ_keeps_other_refs(self):
        proc, process = self.process_fixture()
        original = Path.stat
        def stat(path, *args, **kwargs):
            if path == process:
                raise AssertionError('procfs ownership is not a credential check')
            return original(path, *args, **kwargs)
        with patch.object(Path, 'stat', stat):
            references = SNAP.process_references(proc)
        self.assertTrue(any(b'baloot-snap-held' in ref for ref in references))
        old = self.snapshot()
        held = self.snapshot('baloot-snap-held')
        # An unreadable environment must not discard cmdline/cwd/fd evidence.
        (process/'cmdline').write_bytes(os.fsencode(held/'prep.sh'))
        original_read = Path.read_bytes
        def read_bytes(p):
            if p == process/'environ':
                raise PermissionError('nondumpable child')
            return original_read(p)
        scanner = SNAP.process_references
        with patch.object(Path, 'read_bytes', read_bytes), \
             patch.object(SNAP, 'process_references', side_effect=lambda: scanner(proc)):
            SNAP.retire_snapshots(self.root)
        self.assertTrue(held.exists())
        self.assertFalse(old.exists())

    def test_unreadable_fd_inventory_keeps_environment_reference_and_sweeps_others(self):
        proc, process = self.process_fixture()
        held = self.snapshot('baloot-snap-held')
        old = self.snapshot()
        (process/'environ').write_bytes(b'PREP_SOURCE_ROOT='+os.fsencode(held)+b'\0')
        scanner = SNAP.process_references
        original = Path.iterdir
        def iterdir(p):
            if p == process/'fd':
                raise PermissionError('fd inventory denied')
            return original(p)
        with patch.object(Path, 'iterdir', iterdir), \
             patch.object(SNAP, 'process_references', side_effect=lambda: scanner(proc)):
            SNAP.retire_snapshots(self.root)
        self.assertTrue(held.exists())
        self.assertFalse(old.exists())

    def test_undecidable_candidate_kept_while_other_old_candidate_removed(self):
        unknown = self.snapshot('baloot-snap-unknown')
        old = self.snapshot()
        original = SNAP.os.open
        def open_path(path, *args, **kwargs):
            if Path(path) == unknown:
                raise PermissionError('cannot establish candidate lease')
            return original(path, *args, **kwargs)
        with patch.object(SNAP.os, 'open', open_path):
            self.sweep()
        self.assertTrue(unknown.exists())
        self.assertFalse(old.exists())

    def test_real_entry_acquires_lease_before_snapshot_bootstrap(self):
        source = (ROOT/'prep.sh').read_text()
        self.assertLess(source.index('flock -s "$PREP_SNAPSHOT_FD"'), source.index('_prep_root=$(python3'))
