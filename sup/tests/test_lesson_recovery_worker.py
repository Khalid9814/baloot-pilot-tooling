"""Autonomous lesson journal recovery is retried alongside periodic sync."""
import os
from pathlib import Path
import subprocess
import unittest

ROOT=Path(__file__).resolve().parents[2]
WORKER=ROOT/'sup/cmdlink-worker.sh'


class LessonRecoveryWorker(unittest.TestCase):
    def test_periodic_step_runs_sync_after_recovery_failure(self):
        source=WORKER.read_text()
        start=source.index('  if [ -d /home/khalid/work/baloot-autopilot3 ] && [ $((n_ap3 % 15)) = 0 ]')
        end=source.index('\n  # Claude 2026-11-07 (root fix)',start)
        block=source[start:end]
        block=block.replace('/home/khalid/work/baloot-autopilot3', '"$PILOT"')
        with self.subTest(loop_step=True):
            import tempfile
            with tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp); (root/'sup').mkdir()
                calls=root/'calls'; log=root/'log'
                fake=root/'sup/add-lesson.sh'
                fake.write_text('#!/bin/sh\necho recovery >> "$CALLS"\nexit 1\n');fake.chmod(0o755)
                script='''run_handler(){ echo "$1" >> "$CALLS"; }
n_ap3=15
PILOT="$PILOT"; log="$LOG"
'''+block
                env=dict(os.environ,PILOT=str(root),CALLS=str(calls),LOG=str(log))
                result=subprocess.run(['bash','-c',script],env=env,capture_output=True,text=True,timeout=10)
                self.assertEqual(result.returncode,0,result.stderr)
                self.assertEqual(calls.read_text().splitlines(),['recovery','ap3-sync'])
                self.assertIn('lesson recovery failed',log.read_text())


if __name__=='__main__': unittest.main()
