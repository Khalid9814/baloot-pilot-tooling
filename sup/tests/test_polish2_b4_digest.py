"""Digest collection is bounded and performs no deferred queue release."""
import fcntl
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest

ROOT=Path(__file__).resolve().parents[2]


class Digest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.pilot=self.root/'pilot';(self.pilot/'sup').mkdir(parents=True)
        from sup.tests.health_fixture import install_health
        install_health(self.pilot)
        self.state=self.root/'isolated-state';self.d=self.state/'sup-digest';self.d.mkdir(parents=True)
        self.repo=self.root/'repo';self.repo.mkdir();self.bins=self.root/'bin';self.bins.mkdir()
        self.script=self.pilot/'sup/digest.sh';shutil.copy2(ROOT/'sup/digest.sh',self.script)
        self.live=self.pilot/'baloot-state'
        for state in (self.live,self.state):
            for name in ('priority-deferred','priority-queue'):(state/name).mkdir(parents=True)
        # Real release implementation, with its absolute live path redirected to
        # a second disposable root. It would mutate the wrong state if invoked.
        source=(ROOT/'deferred-release.sh').read_text().replace('/home/khalid/work/baloot-autopilot3',str(self.pilot))
        (self.pilot/'deferred-release.sh').write_text(source)
        (self.pilot/'sup/lost-work.py').write_text('')
        (self.pilot/'sup/review-evidence.py').write_text('raise SystemExit(1)')
        gh=self.bins/'gh';gh.write_text('#!/bin/bash\nif [ "${HANG_GH:-0}" = 1 ]; then sleep 30; fi\ncase " $* " in *" pr view "*) echo MERGED ;; esac\n');gh.chmod(0o755)
        self.env=dict(os.environ,PATH=str(self.bins)+':'+os.environ['PATH'],DIGEST_STATE=str(self.state),DIGEST_REPO=str(self.repo))
        (self.pilot/'baloot-log.txt').write_text('2026-11-12T00:00:00Z PR #1 merged (fixture)\n')
        (self.d/'log-offset').write_text('0\n')

    def run_digest(self,**env):
        return subprocess.run(['bash',str(self.script)],env=dict(self.env,**env),capture_output=True,text=True,timeout=7)

    def test_G037_reporting_never_runs_real_queue_mutator(self):
        deferred=self.live/'priority-deferred/task.md'
        content='RETRY-AFTER-MERGE: 1\nTASK_CODE: TEST\n';deferred.write_text(content)
        # Prove the real callee actually releases this exact fixture.
        subprocess.run(['bash',str(self.pilot/'deferred-release.sh')],env=self.env,check=True,capture_output=True)
        released=self.live/'priority-queue/task.md';self.assertTrue(released.exists())
        released.unlink();deferred.write_text(content)
        r=self.run_digest();self.assertEqual(r.returncode,0,r.stderr)
        self.assertTrue(deferred.exists());self.assertFalse(released.exists())

    def test_G118_total_deadline_keeps_cursor_and_releases_lock(self):
        start=time.monotonic();r=self.run_digest(HANG_GH='1',DIGEST_TIMEOUT='1')
        self.assertNotEqual(r.returncode,0);self.assertLess(time.monotonic()-start,5)
        self.assertIn('collection failed',r.stderr)
        self.assertEqual((self.d/'log-offset').read_text(),'0\n')
        with (self.d/'digest.lock').open('a') as lock:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        self.assertEqual(self.run_digest().returncode,0)

    def test_G118_busy_collector_has_bounded_lock_wait(self):
        with (self.d/'digest.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            r=self.run_digest(DIGEST_LOCK_TIMEOUT='1')
        self.assertNotEqual(r.returncode,0);self.assertIn('lock',r.stderr)
        self.assertEqual((self.d/'log-offset').read_text(),'0\n')


if __name__=='__main__':unittest.main()
