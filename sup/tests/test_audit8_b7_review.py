"""Review marking with real git graphs and controlled evidence verification."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[2]

class Review(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='b7-review-');self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.pilot=self.root/'pilot';(self.pilot/'sup').mkdir(parents=True)
        for n in ['review.sh','patch-id.sh']:shutil.copy2(ROOT/'sup'/n,self.pilot/'sup'/n)
        (self.pilot/'sup/review-evidence.py').write_text('import sys\nprint("https://github.com/Khalid9814/baloot-platform/pull/1#issuecomment-8 8 2026-11-12T00:00:00Z")\n')
        self.repo=self.root/'repo';self.repo.mkdir();self.state=self.root/'state';self.state.mkdir()
        self.env=dict(os.environ,REVIEW_STATE=str(self.state),REVIEW_REPO=str(self.repo),GIT_AUTHOR_NAME='fixture',GIT_AUTHOR_EMAIL='fixture@test',GIT_COMMITTER_NAME='fixture',GIT_COMMITTER_EMAIL='fixture@test')
        self.git('init','-q');self.git('config','core.hooksPath','/dev/null');(self.repo/'base').write_text('base');self.git('add','.');self.git('commit','-qm','base')
        self.git('update-ref','refs/remotes/origin/main','HEAD');self.git('checkout','-qb','topic')
        (self.repo/'README.md').write_text('review me');self.git('add','.');self.git('commit','-qm','doc')
        self.head=self.git('rev-parse','HEAD');self.git('remote','add','origin',str(self.repo));
        for n in range(1,13):self.git('update-ref',f'refs/pull/{n}/head','HEAD')
        self.git('update-ref','refs/heads/main','origin/main')
    def git(self,*args):return subprocess.run(['git',*args],cwd=self.repo,env=self.env,capture_output=True,text=True,check=True).stdout.strip()
    def mark(self,n=1,env=None):return subprocess.run(['bash',str(self.pilot/'sup/review.sh'),str(n),'--mark'],env=env or self.env,capture_output=True,text=True,timeout=30)
    def test_F122_excluded_only_nonempty_pr_can_be_reviewed(self):
        r=self.mark();self.assertEqual(r.returncode,0,r.stderr);self.assertIn(self.head,(self.state/'sup-reviewed').read_text())
        self.git('update-ref','refs/pull/2/head','origin/main');self.assertNotEqual(self.mark(2).returncode,0,'truly empty diff remains refused')
    def code_change(self):
        (self.repo/'code.txt').write_text('code');self.git('add','.');self.git('commit','-qm','code')
        for n in range(1,13):self.git('update-ref',f'refs/pull/{n}/head','HEAD')
    def test_F120_storage_failure_is_not_success(self):
        self.code_change();(self.root/'not-directory').write_text('file')
        r=self.mark(env=dict(self.env,REVIEW_STATE=str(self.root/'not-directory/state')))
        self.assertNotEqual(r.returncode,0,r.stdout);self.assertNotIn('marked reviewed',r.stdout)
    def test_F119_concurrent_registry_transactions_keep_every_row(self):
        self.code_change();(self.state/'sup-reviewed').write_text('99 retained old\n')
        # Interpose mv only to widen the old fixed-temp race deterministically.
        bins=self.root/'bin';bins.mkdir();mv=shutil.which('mv')
        (bins/'mv').write_text('#!/bin/bash\nsleep 0.05\nexec '+mv+' "$@"\n');(bins/'mv').chmod(0o755)
        env=dict(self.env,PATH=str(bins)+':'+os.environ['PATH'])
        ps=[subprocess.Popen(['bash',str(self.pilot/'sup/review.sh'),str(n),'--mark'],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True) for n in range(1,13)]
        results=[(p,p.communicate(timeout=30)) for p in ps]
        for p,(out,err) in results:self.assertEqual(p.returncode,0,out+err)
        rows=(self.state/'sup-reviewed').read_text().splitlines()
        self.assertEqual({r.split()[0] for r in rows},{'99',*(str(n) for n in range(1,13))})
        self.assertTrue(all(len(r.split())==6 for r in rows if not r.startswith('99 ')))
