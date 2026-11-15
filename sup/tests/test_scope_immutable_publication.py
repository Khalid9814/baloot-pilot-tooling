"""Hosted fault injection for complete-before-publish content-addressed storage."""
import errno
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from scope_production import storage


class ImmutablePublication(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.root=Path(temporary.name);self.target=self.root/'digest';self.raw=b'complete immutable evidence\n'

    def temporary_files(self):return list(self.root.glob('.scope-*'))

    def test_partial_write_error_and_short_write_never_publish_digest(self):
        opened=os.fdopen
        for short in (False,True):
            with self.subTest(short=short):
                target=self.target
                class InterruptedWriter:
                    def __init__(self,stream):self.stream=stream
                    def __enter__(self):return self
                    def __exit__(self,*args):return self.stream.__exit__(*args)
                    def write(self,raw):
                        count=self.stream.write(raw[:5]);self.stream.flush()
                        if target.exists():raise AssertionError('partial digest became visible')
                        if short:return count
                        raise OSError(errno.ENOSPC,'injected disk full')
                with patch.object(storage.os,'fdopen',side_effect=lambda fd,mode:InterruptedWriter(opened(fd,mode))),self.assertRaises(OSError):
                    storage.immutable(self.target,self.raw)
                self.assertFalse(self.target.exists());self.assertEqual(self.temporary_files(),[])
                storage.immutable(self.target,self.raw);self.assertEqual(self.target.read_bytes(),self.raw)
                self.target.unlink()

    def test_file_fsync_or_link_failure_keeps_target_absent_and_retryable(self):
        for operation in ('fsync','link'):
            with self.subTest(operation=operation):
                with patch.object(storage.os,operation,side_effect=OSError(errno.ENOSPC,'injected before publication')),self.assertRaises(OSError):
                    storage.immutable(self.target,self.raw)
                self.assertFalse(self.target.exists());self.assertEqual(self.temporary_files(),[])
                storage.immutable(self.target,self.raw);self.assertEqual(self.target.read_bytes(),self.raw)
                self.target.unlink()

    def test_link_publication_happens_after_complete_write_and_file_fsync(self):
        fsync=os.fsync;link=os.link;events=[]
        def sync(fd):
            events.append('directory-sync' if stat.S_ISDIR(os.fstat(fd).st_mode) else 'file-sync')
            return fsync(fd)
        def publish(source,target,**kwargs):
            self.assertEqual(Path(source).parent,self.target.parent)
            self.assertEqual(Path(source).read_bytes(),self.raw)
            self.assertEqual(events,['file-sync']);self.assertFalse(self.target.exists())
            self.assertFalse(kwargs['follow_symlinks']);events.append('exclusive-link')
            return link(source,target,**kwargs)
        with patch.object(storage.os,'fsync',side_effect=sync),patch.object(storage.os,'link',side_effect=publish),\
                patch.object(storage.os,'replace',side_effect=AssertionError('immutable must not overwrite')):
            storage.immutable(self.target,self.raw)
        self.assertEqual(events,['file-sync','exclusive-link','directory-sync'])
        self.assertEqual(self.target.read_bytes(),self.raw);self.assertEqual(self.temporary_files(),[])

    def test_existing_or_concurrently_published_wrong_target_is_never_replaced(self):
        link=os.link;wrong=b'x'*len(self.raw)
        for raced in (False,True):
            with self.subTest(raced=raced):
                def competing(source,target,**kwargs):
                    Path(target).write_bytes(wrong)
                    return link(source,target,**kwargs)
                if not raced:self.target.write_bytes(wrong)
                with patch.object(storage.os,'link',side_effect=competing),self.assertRaisesRegex(ValueError,'collision'):
                    storage.immutable(self.target,self.raw)
                self.assertEqual(self.target.read_bytes(),wrong);self.assertEqual(self.temporary_files(),[])
                self.target.unlink()

    def test_matching_concurrent_publication_is_accepted_without_overwrite(self):
        link=os.link
        def competing(source,target,**kwargs):
            Path(target).write_bytes(self.raw)
            return link(source,target,**kwargs)
        with patch.object(storage.os,'link',side_effect=competing):storage.immutable(self.target,self.raw)
        self.assertEqual(self.target.read_bytes(),self.raw);self.assertEqual(self.temporary_files(),[])

    def test_parent_fsync_failure_leaves_complete_target_and_retry_syncs_parent(self):
        fsync=os.fsync
        def failing(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):raise OSError(errno.EIO,'injected directory fsync failure')
            return fsync(fd)
        with patch.object(storage.os,'fsync',side_effect=failing),self.assertRaises(OSError):storage.immutable(self.target,self.raw)
        self.assertEqual(self.target.read_bytes(),self.raw);self.assertEqual(self.temporary_files(),[])
        modes=[]
        def retry(fd):modes.append(os.fstat(fd).st_mode);return fsync(fd)
        with patch.object(storage.os,'fsync',side_effect=retry),\
                patch.object(storage.tempfile,'mkstemp',side_effect=AssertionError('matching target must not be rewritten')):
            storage.immutable(self.target,self.raw)
        self.assertEqual(len(modes),1);self.assertTrue(stat.S_ISDIR(modes[0]))

    def test_real_child_crash_mid_write_leaves_only_unpublished_temp(self):
        script='''import os,sys
from pathlib import Path
from scope_production import storage
opened=os.fdopen
class CrashWriter:
    def __init__(self,stream):self.stream=stream
    def __enter__(self):return self
    def __exit__(self,*args):return self.stream.__exit__(*args)
    def write(self,raw):
        self.stream.write(raw[:5]);self.stream.flush();os._exit(73)
storage.os.fdopen=lambda fd,mode:CrashWriter(opened(fd,mode))
storage.immutable(Path(sys.argv[1]),bytes.fromhex(sys.argv[2]))
'''
        sup=Path(__file__).resolve().parents[1]
        env=dict(os.environ,PYTHONPATH=os.pathsep.join([str(sup),str(sup.parent),os.environ.get('PYTHONPATH','')]))
        result=subprocess.run([sys.executable,'-c',script,str(self.target),self.raw.hex()],env=env,capture_output=True,timeout=15)
        self.assertEqual(result.returncode,73,result.stderr.decode(errors='replace'))
        self.assertFalse(self.target.exists());self.assertTrue(self.temporary_files())
        self.assertTrue(all(path.read_bytes()==self.raw[:5] for path in self.temporary_files()))
        storage.immutable(self.target,self.raw);self.assertEqual(self.target.read_bytes(),self.raw)
