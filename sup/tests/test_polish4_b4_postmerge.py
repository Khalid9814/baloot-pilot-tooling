"""G074/G077 actual postmerge shell, real reservation/launcher, fake expensive tools.
CI: sup/enforcement-selftest.sh discovery.
"""
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest
from unittest.mock import patch
from sup.tests import test_audit8_b9_shell as fixtures

SUP=Path(__file__).resolve().parents[1]
TOOLS=Path(os.environ.get('PILOT_TEST_TOOLS_ROOT','/home/khalid/work/devtools4-wt'))/'devtools'


class Postmerge(unittest.TestCase):
    def setUp(self):
        f=fixtures.Postmerge();f.setUp();self.addCleanup(f.doCleanups);self.f=f
        self.env=dict(CODEX_TASKS_DEVTOOLS=str(TOOLS),GATE_SLOT_DIR=str(f.root/'slots'),
                      HOME=str(f.root/'home'),FLUTTER_ROOT=str(f.root/'custom-sdk'))
        (f.root/'home').mkdir()
        # Real launcher acquisition is exercised without waiting in its poll loop.
        (f.root/'gate.py').write_text('import os\nfrom pathlib import Path\nassert os.environ["GATE_SLOT_HELD"]=="1"\nassert Path(os.environ["TMPDIR"]).is_dir()\nprint("gate executed")\n')

    def test_G074_busy_pilot_reservation_defers_all_setup_and_release_runs_once(self):
        f=self.f;waiting=f.root/'waiting'
        f.stub('sleep','touch "'+str(waiting)+'"\n/bin/sleep .02\n')
        f.stub('npm','echo npm >> "'+str(f.root/'npm-started')+'"\n')
        lock=(f.root/'pilot/.gate.lock').open('w');fcntl.flock(lock,fcntl.LOCK_EX)
        env=dict(os.environ,**self.env,PATH=str(f.root/'bin')+':'+os.environ['PATH'])
        proc=subprocess.Popen(['bash',str(f.script),'7',f.sha],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        try:
            deadline=time.monotonic()+8
            while not waiting.exists() and proc.poll() is None and time.monotonic()<deadline:time.sleep(.01)
            self.assertTrue(waiting.exists(),'postmerge did not wait for the held pilot lock')
            self.assertFalse((f.root/'npm-started').exists())
            self.assertFalse((f.state/'postmerge-heavy-7.attempt.json').exists())
        finally:
            fcntl.flock(lock,fcntl.LOCK_UN);lock.close()
            out,err=proc.communicate(timeout=15)
        self.assertEqual(proc.returncode,0,out+err)
        self.assertEqual((f.root/'npm-started').read_text().splitlines(),['npm','npm'])
        self.assertTrue((f.state/'postmerge-heavy-7.attempt.json').is_file())
        self.assertEqual(len((f.state/'heavy-gate-pass.tsv').read_text().splitlines()),1)

    def test_G074_configured_second_host_reservation_is_used(self):
        f=self.f
        with (f.root/'pilot/.gate.lock').open('w') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            with patch.dict(os.environ,dict(self.env,BALOOT_HEAVY_LOCKS='2')):r=f.run_()
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        self.assertTrue((f.root/'pilot/.gate.lock.2').is_file())

    def mobile(self,version='3.35.4',present=True):
        f=self.f;sdk=f.root/'custom-sdk';(sdk/'bin/cache/dart-sdk').mkdir(parents=True)
        machine=dict(frameworkVersion=version,dartSdkVersion='3.9.2',channel='stable',repositoryUrl='https://github.com/flutter/flutter.git',frameworkRevision='a'*40,engineRevision='b'*40)
        flutter=sdk/'bin/flutter'
        flutter.write_text('#!/bin/bash\nif [[ "$*" == *--machine* ]]; then echo '+__import__('shlex').quote(json.dumps(machine))+'; else echo CUSTOM-PUB; fi\n');flutter.chmod(0o755)
        (sdk/'bin/cache/dart-sdk/version').write_text('3.9.2')
        # An alternative conventional SDK must never override the selected root.
        default=f.root/'home/development/flutter/bin';default.mkdir(parents=True)
        other=default/'flutter';other.write_text('#!/bin/bash\necho WRONG-DEFAULT >&2\nexit 99\n');other.chmod(0o755)
        if not present:flutter.unlink();other.unlink()
        f.stub('git','''case "$*" in *"worktree add"*)
r="${@: -2:1}"
mkdir -p "$r/apps/api" "$r/apps/mobile"
printf 'environment:\\n  flutter: 3.35.4\\n' > "$r/apps/mobile/pubspec.yaml"
printf '{"flutter":"3.35.4"}' > "$r/.fvmrc"
;; *rev-parse*) echo aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa;; esac
exit 0
''')

    def test_G077_explicit_sdk_pin_validates_and_setup_uses_selected_launcher(self):
        self.mobile();f=self.f
        with patch.dict(os.environ,self.env):r=f.run_()
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        log=next((f.state/'gate-logs').glob('*.log')).read_text()
        self.assertIn('CUSTOM-PUB',log);self.assertNotIn('WRONG-DEFAULT',log)

    def test_G077_missing_or_mismatched_sdk_retains_failure_without_gate(self):
        for version,present in [('3.35.4',False),('3.34.0',True)]:
            # Each subcase needs fresh receipt state and shell fixture.
            with self.subTest(version=version,present=present):
                self.mobile(version,present);f=self.f
                with patch.dict(os.environ,self.env):r=f.run_()
                self.assertNotEqual(r.returncode,0,r.stdout+r.stderr)
                self.assertFalse((f.state/'heavy-gate-pass.tsv').exists())
                self.assertFalse((f.state/'postmerge-heavy-7.attempt.json').exists())
                log=next((f.state/'gate-logs').glob('*.log')).read_text()
                self.assertIn('INSTALL flutter-sdk EXIT',log)
                self.assertIn('SDK missing' if not present else 'differs from repository pin',log)
                # Restore the fresh fixture for the second independent case.
                if not present:
                    self.doCleanups();self.setUp()


if __name__=='__main__':unittest.main()
