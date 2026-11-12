"""Governor writer serialization at the public entrypoint, isolated root only."""
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[2]


class Governor(unittest.TestCase):
    def test_G169_public_invocation_waits_for_stable_root_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);state=root/'baloot-state';state.mkdir()
            with (state/'.governor.lock').open('a') as lock:
                fcntl.flock(lock,fcntl.LOCK_EX)
                command='import runpy,sys; g=runpy.run_path(sys.argv[1]); print("ready",flush=True); sys.exit(g["main"](["--root",sys.argv[2]]))'
                child=subprocess.Popen([sys.executable,'-B','-c',command,str(ROOT/'governor.py'),tmp],
                    stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
                self.addCleanup(lambda:child.poll() is None and child.kill())
                self.assertEqual(child.stdout.readline().strip(),'ready')
                try:
                    with self.assertRaises(subprocess.TimeoutExpired):child.communicate(timeout=.3)
                    self.assertFalse((state/'watchdog/gov.json').exists())
                finally:fcntl.flock(lock,fcntl.LOCK_UN)
                out,err=child.communicate(timeout=10)
                self.assertEqual(child.returncode,0,out+err)

    def test_G169_concurrent_runs_publish_unique_coherent_generations(self):
        with tempfile.TemporaryDirectory() as tmp:
            env=dict(os.environ,BALOOT_GOV_TEST='cpu10=0,cpu60=0,mem60=0,io60=0,load1=0')
            commands=[[sys.executable,'-B',str(ROOT/'governor.py'),'--root',tmp] for _ in range(8)]
            children=[subprocess.Popen(c,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True) for c in commands]
            for child in children:
                out,err=child.communicate(timeout=15)
                self.assertEqual(child.returncode,0,out+err)
            state=Path(tmp)/'baloot-state';record=json.loads((state/'watchdog/gov.json').read_text())
            limits=dict(line.split('=',1) for line in (state/'load-level').read_text().splitlines())
            self.assertIn('generation',record)
            self.assertEqual(record['generation'],limits['GENERATION'])
            self.assertEqual(record['level'],limits['LEVEL'])
            self.assertEqual(str(record['slots']),limits['SLOTS'])
            self.assertEqual(str(record['workers']),limits['VITEST_WORKERS'])
            self.assertEqual(list(state.rglob('*.tmp')),[])
