"""Opposite-pressure hosts retain independent scheduling state (G144)."""
from sup.cmdlink.source import read_cmdlink
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from sup.tests import test_audit8_b4_sync as fixture

class HostState(unittest.TestCase):
    def test_G144_full_sync_preserves_host_pressure_and_cleanup_stamps(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); script=fixture.SyncTests().fixture(root)
            for host, level in (('remote','red'),('local','green')):
                state=root/host/'baloot-autopilot3/baloot-state'
                (state/'watchdog').mkdir()
                (state/'watchdog/gov.json').write_text('{"level":"'+level+'","calm":3,"since":1}')
                (state/'load-level').write_text('LEVEL='+level+'\nSLOTS='+('2' if level=='red' else '5')+'\n')
                (state/'.last-deep-clean').write_text(host+' cleanup')
                (state/'.last-clean').write_text(host+' periodic cleanup')
                if host=='local':
                    for name in ('watchdog/gov.json','load-level','.last-deep-clean','.last-clean'):os.utime(state/name,(1,1))
            env={**os.environ,'PATH':str(root/'bin')+':'+os.environ['PATH'],
                 'LOCAL_WORK':str(root/'local'),'REMOTE_WORK':str(root/'remote')}
            # Verification follows the receipt, after the transport helper.
            result=subprocess.run(['bash','-c',script+'\nrun_handler ap3-sync'],env=env,capture_output=True,text=True,timeout=20)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            self.assertIn('SYNC-VERIFY OK',result.stdout)
            state=root/'local/baloot-autopilot3/baloot-state'
            self.assertIn('green',(state/'load-level').read_text())
            self.assertIn('green',(state/'watchdog/gov.json').read_text())
            self.assertEqual((state/'.last-deep-clean').read_text(),'local cleanup')
            self.assertEqual((state/'.last-clean').read_text(),'local periodic cleanup')
            self.assertIn('red',(state/'host-capacity/khalidWorks.json').read_text())
            remote=root/'remote/baloot-autopilot3/baloot-state'
            self.assertIn('red',(remote/'load-level').read_text())
            self.assertIn('green',(remote/'host-capacity/sknana.json').read_text())
            self.assertEqual((state/'focus-only.txt').read_text(),'SAFE')

    def test_G144_periodic_fast_transfer_preserves_host_state(self):
        # Execute the actual two periodic transfer blocks once, without the service loop.
        from sup.tests.test_polish2_b2_sync import SOURCE
        source=read_cmdlink(SOURCE); start=source.index('  # Claude 2026-11-07 (root fix): state written')
        end=source.index('  if [ $((n_ap3 % 3)) = 0 ]',start)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); script=fixture.SyncTests().fixture(root)
            for host, level in (('remote','red'),('local','green')):
                state=root/host/'baloot-autopilot3/baloot-state'
                (state/'load-level').write_text('LEVEL='+level+'\n')
                (state/'.last-deep-clean').write_text(host)
            # These files also prove each direction transfers its actual intended records.
            (root/'local/baloot-autopilot3/baloot-state/evidence-7.md').write_text('worker evidence')
            (root/'remote/baloot-autopilot3/baloot-state/guidance-7.md').write_text('supervisor guidance')
            block=source[start:end].replace('/home/khalid/work',str(root/'local'))
            env={**os.environ,'PATH':str(root/'bin')+':'+os.environ['PATH'],
                 'LOCAL_WORK':str(root/'local'),'REMOTE_WORK':str(root/'remote')}
            result=subprocess.run(['bash','-c',script+'\nn_ap3=1\n'+block],env=env,capture_output=True,text=True,timeout=20)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            self.assertIn('green',(root/'local/baloot-autopilot3/baloot-state/load-level').read_text())
            self.assertIn('red',(root/'remote/baloot-autopilot3/baloot-state/load-level').read_text())
            self.assertEqual((root/'local/baloot-autopilot3/baloot-state/guidance-7.md').read_text(),'supervisor guidance')
