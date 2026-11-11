"""Batch 9 Git and syscall evidence boundaries, all in temporary fixtures."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'sup'))
import pilot_git
import git_worktree_guard
from isolation_audit import access_events,trace_complete,verify
from sup.tests import test_isolation as iso_fixture


class Git(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.repo=self.root/'repo';self.repo.mkdir();self.outside=self.root/'outside';self.outside.mkdir()
        self.git('init','-q');self.git('config','user.name','fixture');self.git('config','user.email','fixture@example.test')
        (self.repo/'file').write_text('one');self.git('add','.');self.git('commit','-qm','base')
    def git(self,*args):
        return subprocess.run(['/usr/bin/git','-C',str(self.repo),*args],capture_output=True,text=True,check=True).stdout
    def command(self,args,cwd):
        old=Path.cwd()
        try:os.chdir(cwd);return pilot_git.command(args)
        finally:os.chdir(old)
    def test_F206_explicit_gitdir_from_outside_cannot_run_repo_filter(self):
        marker=self.root/'executed';self.git('config','core.worktree',str(self.repo))
        self.git('config','filter.planted.clean','touch '+str(marker))
        (self.repo/'.gitattributes').write_text('* filter=planted\n')
        with self.assertRaisesRegex(ValueError,'setting|explicit|configuration'):
            argv=self.command(['--git-dir='+str(self.repo/'.git'),'add','-A'],self.outside)
            subprocess.run(argv,env=pilot_git.environment(),cwd=self.outside,check=True,capture_output=True)
        self.assertFalse(marker.exists())
    def test_F206_explicit_clean_repository_still_works(self):
        argv=self.command(['--git-dir='+str(self.repo/'.git'),'--work-tree='+str(self.repo),'rev-parse','HEAD'],self.outside)
        result=subprocess.run(argv,env=pilot_git.environment(),cwd=self.outside,capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(result.stdout,self.git('rev-parse','HEAD'))
    def test_F208_object_reads_do_not_walk_worktree_but_still_check_config(self):
        with patch.object(git_worktree_guard,'refuse_nested',side_effect=AssertionError('dependency walk')):
            argv=self.command(['rev-parse','HEAD'],self.repo)
        self.assertIn('rev-parse',argv)
        self.git('config','filter.planted.clean','true')
        with patch.object(git_worktree_guard,'refuse_nested',side_effect=AssertionError('dependency walk')):
            with self.assertRaisesRegex(ValueError,'setting'):self.command(['cat-file','-t','HEAD'],self.repo)
    def test_F208_mutations_keep_nested_repository_guard(self):
        nested=self.repo/'node_modules/pkg/.git';nested.mkdir(parents=True)
        with self.assertRaisesRegex(ValueError,'nested'):self.command(['add','-A'],self.repo)


class Traces(unittest.TestCase):
    def fixture(self):
        f=iso_fixture.EvidenceTests();f.setUp();self.addCleanup(f.tearDown);return f
    def test_F209_missing_successful_child_cannot_be_certified(self):
        f=self.fixture();f.add_trace_line('3.500 clone(child_stack=NULL, flags=SIGCHLD) = 101')
        f.reseal()
        with self.assertRaisesRegex(ValueError,'complete'):verify(f.root)
        (f.root/'trace.101').write_text('3.600 +++ exited with 0 +++\n');f.reseal();verify(f.root)
    def test_F209_pid_namespace_translation_uses_host_child_id(self):
        f=self.fixture();f.add_trace_line("3.500 clone3({flags=CLONE_VM|SIGCHLD}, 88) = 2 /* 101 in strace's PID NS */")
        (f.root/'trace.2').write_text('3.600 +++ exited with 0 +++\n');f.reseal()
        with self.assertRaisesRegex(ValueError,'complete'):verify(f.root)
        (f.root/'trace.101').write_text('3.600 +++ exited with 0 +++\n');f.reseal();verify(f.root)
    def test_F209_failed_creation_and_child_zero_need_no_new_trace(self):
        f=self.fixture()
        f.add_trace_line('3.500 fork() = -1 EAGAIN (Resource temporarily unavailable)')
        f.add_trace_line('3.600 clone(child_stack=NULL, flags=SIGCHLD) = 0')
        f.reseal();verify(f.root)
    def test_F210_quoted_path_and_argv_are_not_diagnostics_or_clone_flags(self):
        f=self.fixture()
        f.add_trace_line('3.200 openat(AT_FDCWD, "detached-review.md", O_RDONLY) = -1 ENOENT (No such file)')
        f.add_trace_line('3.300 execve("/usr/bin/echo", ["CLONE_UNTRACED", "strace: ??? <unfinished ...>"], 0x123) = 0')
        self.assertTrue(trace_complete(f.trace));f.reseal();verify(f.root)
    def test_F210_real_diagnostic_and_untraced_creation_still_refuse(self):
        f=self.fixture();original=f.trace.read_text()
        for line in ['strace: Process 123 detached','3.500 clone(child_stack=NULL, flags=CLONE_UNTRACED|SIGCHLD) = 0',
                     '3.500 openat(AT_FDCWD, "x", O_RDONLY <unfinished ...>']:
            f.trace.write_text(original);f.add_trace_line(line);f.reseal()
            with self.subTest(line=line),self.assertRaises(ValueError):verify(f.root)


if __name__=='__main__':unittest.main()
