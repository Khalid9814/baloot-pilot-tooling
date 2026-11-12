"""Exercise the actual cleanup entrypoint with every output redirected to /tmp."""
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

ROOT=Path(__file__).resolve().parents[2]
LIVE='/home/khalid/work/baloot-autopilot3'

class Cleanup(unittest.TestCase):
    def test_F253_shell_entrypoint_preserves_fd_only_run_and_uses_reaper(self):
        with tempfile.TemporaryDirectory(prefix='b7-clean-') as d:
            root=Path(d);pilot=root/'pilot';(pilot/'sup').mkdir(parents=True);(pilot/'baloot-state').mkdir()
            from sup.tests.c2_fixture_runtime import install
            install(pilot/'sup')
            (pilot/'sup/resource_lifetime.py').write_bytes((ROOT/'sup/resource_lifetime.py').read_bytes())
            active=pilot/'baloot-runs/old/repo';active.mkdir(parents=True);f=active/'held';f.write_text('keep')
            idle=pilot/'baloot-runs/idle/repo';idle.mkdir(parents=True);(idle/'old').touch()
            reaper=(ROOT/'sup/reap.py').read_text().replace(LIVE,str(pilot)).replace('/home/khalid/work/baloot-platform',str(root/'absent-repo'))
            # audit11 b4-ledger G047: unknown readers conservatively defer cleanup.
            # Select the known test process; its real descriptors remain the proof.
            reaper=reaper.replace('ps = procs() if ps is None else ps',
                'ps = [p for p in procs() if p[0] == '+str(os.getpid())+'] if ps is None else ps')
            reaper=reaper.replace('used_paths(procs())','used_paths([p for p in procs() if p[0]=='+str(os.getpid())+'])')
            (pilot/'sup/reap.py').write_text(reaper)
            (pilot/'sup/tmp-clean.sh').write_text('#!/bin/bash\nexit 0\n');(pilot/'sup/tmp-clean.sh').chmod(0o755)
            source=(ROOT/'clean-runs.sh').read_text().replace(LIVE,str(pilot)).replace('/home/khalid/work/baloot-platform',str(root/'absent-repo')).replace('/home/khalid/work/baloot-cache',str(root/'cache')).replace('/home/khalid/.cache/baloot-npm',str(root/'npm')).replace('/tmp/npm-cache-',str(root/'npm-cache-')).replace('/tmp/baloot-clean-runs.lock',str(root/'clean.lock'))
            entry=pilot/'clean.sh';entry.write_text(source)
            old=time.time()-4*86400
            for parent,dirs,files in os.walk(pilot/'baloot-runs',topdown=False):
                for n in files:os.utime(Path(parent)/n,(old,old))
                os.utime(parent,(old,old))
            with f.open():
                result=subprocess.run(['bash',str(entry)],capture_output=True,text=True,timeout=30)
                self.assertEqual(result.returncode,0,result.stderr)
                self.assertTrue(f.exists(),'an open fd must protect the run')
                self.assertFalse(idle.exists(),'unused old run should still be cleaned')
