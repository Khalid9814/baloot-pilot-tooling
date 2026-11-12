"""Disposable baseline and launcher regressions; no live tools or credentials."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from sup.tests.test_isolation import isolate, fixture_config
from sup.tests.test_audit8_b6_baseline import SUP, SHA


class Preflight(unittest.TestCase):
    def test_g128_timeout_is_incomplete_shadow_and_sealed_refusal_in_prove(self):
        for mode in ('shadow', 'prove', 'enforce'):
            prove=mode!='shadow'
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as td:
                root=Path(td); state=root/'state';state.mkdir();(state/'isolation-mode').write_text('enforce' if mode=='enforce' else 'shadow')
                cfg=fixture_config(root)
                count=root/'count'
                command=[sys.executable,'-c','from pathlib import Path;Path('+repr(str(count))+').write_text("once")']
                argv=['isolate.py',*(['--prove'] if mode=='prove' else []),'--',*command]
                original=isolate.guarded_popen
                def launch(cmd,**kwargs):return original(command,**kwargs)
                with patch.object(isolate,'STATE',state),patch.object(sys,'argv',argv), \
                     patch.object(isolate,'command_options',return_value=(str(root/'task'),None,[])), \
                     patch.object(isolate,'configuration',return_value=cfg), \
                     patch.object(isolate,'preflight',side_effect=subprocess.TimeoutExpired('probe',10)), \
                     patch.object(isolate,'guarded_popen',side_effect=launch) as guard, \
                     contextlib.redirect_stderr(io.StringIO()):
                    rc=isolate.main()
                self.assertEqual(rc,125 if prove else 0)
                self.assertEqual(guard.call_count,0 if prove else 1)
                self.assertEqual(count.exists(),not prove)
                receipt=json.loads(next(state.glob('isolation/*/receipt.json')).read_text())
                self.assertFalse(receipt['launcher_complete'])
                self.assertIn('preflight',receipt.get('reason','').lower())

    def test_g128_each_probe_has_a_timeout_and_execution_failure_is_observation(self):
        with tempfile.TemporaryDirectory() as td, \
             patch.object(isolate.shutil,'which',return_value='/fixture/tool'), \
             patch.object(isolate.subprocess,'run',return_value=subprocess.CompletedProcess([],0,b'',b'')) as run:
            self.assertIsNone(isolate.preflight(Path(td)))
            self.assertTrue(all(c.kwargs.get('timeout',0)>0 for c in run.call_args_list))
        with tempfile.TemporaryDirectory() as td, \
             patch.object(isolate.shutil,'which',return_value='/fixture/tool'), \
             patch.object(isolate.subprocess,'run',side_effect=OSError('probe unavailable')):
            self.assertIn('preflight',isolate.preflight(Path(td),network=False))


class Forwarding(unittest.TestCase):
    def test_g140_stderr_failure_drains_large_child_and_seals_refusal(self):
        # Run the complete proven launcher flow in another process so a broken
        # pipe-drain implementation is killed by the bounded regression harness.
        script=r'''
import io,sys
from unittest.mock import patch
from sup.tests.test_isolation import PublicationFlowTests,isolate
original_sandbox=None
real_buffer=io.BytesIO
class Full(real_buffer):
 def write(self,data):raise OSError('fixture destination full')
original_guard=isolate.guarded_popen
def noisy(command,**kw):
 # Force > pipe capacity after a destination error, without changing task stdout.
 index=command.index('-c') if '-c' in command else -1
 if index>=0:
  command=list(command);command[index+1]='import os;os.write(2,b"x"*2000000);'+command[index+1]
 return original_guard(command,**kw)
f=PublicationFlowTests()
with patch.object(io,'BytesIO',Full),patch.object(isolate,'guarded_popen',side_effect=noisy):
 rc,answer,alerts,receipt=f.invoke([0])
assert rc==125 and answer is None and alerts==1,(rc,answer,alerts)
assert not receipt['launcher_complete']
assert 'destination full' in receipt['reason']
'''
        p=subprocess.run([sys.executable,'-B','-c',script],capture_output=True,text=True,timeout=8)
        self.assertEqual(p.returncode,0,p.stderr)


class Baseline(unittest.TestCase):
    def run_case(self,root,phase='ok',workers='3'):
        root=Path(root)
        for name in ('baloot-state','sup','bin','baloot-runs'): (root/name).mkdir()
        if workers is not None:(root/'baloot-state/load-level').write_text('VITEST_WORKERS='+workers+'\n')
        (root/'nm-cache.sh').write_text('''#!/bin/bash
python3 - <<'CHECK'
import fcntl,os
from pathlib import Path
p=Path(os.environ['CASE_ROOT']);f=(p/'.gate.lock').open('a')
try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB);result='released'
except BlockingIOError:result='held'
(p/'setup-lock').write_text(result)
CHECK
if [ "$PHASE" = setup ]; then sleep 20; fi
''')
        (root/'sup/main-known-auto.py').write_text('print("fixture")\n')
        (root/'sup/capacity.sh').write_text('''#!/bin/bash
python3 - <<'CHECK'
import fcntl,os
from pathlib import Path
p=Path(os.environ['CASE_ROOT']);f=(p/'.gate.lock').open('a')
try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB);result='released'
except BlockingIOError:result='held'
(p/'capacity-lock').write_text(result)
CHECK
[ "$PHASE" != capacity ] || sleep 20
''')
        for name,body in {'gh':'mkdir -p "$4/apps/api"', 'git':'echo '+SHA}.items():
            path=root/'bin'/name;path.write_text('#!/bin/bash\n'+body+'\n');path.chmod(0o755)
        runner=root/'gate.py'
        runner.write_text('''import fcntl,json,os
from pathlib import Path
root=Path(os.environ['CASE_ROOT']);f=(root/'.gate.lock').open('a')
try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB);held=False
except BlockingIOError:held=True
(root/'gate-env.json').write_text(json.dumps(dict(workers=os.environ['VITEST_MAX_WORKERS'],path=os.environ['PATH'],held=held)))
Path(os.environ['BALOOT_GATE_BASELINE_OUT']).write_text(json.dumps(dict(main_sha='''+repr(SHA)+''',setup_valid=True,complete=True,steps={'verify':0})))
''')
        source=(SUP/'main-baseline.sh').read_text().replace('/home/khalid/work/baloot-autopilot3',str(root))
        source=source.replace('/home/khalid/work/codex-tasks/devtools/gate_slot_run.py',str(runner))
        # Preserve the production resolution algorithm; the prep bin override
        # and matching literal replacement also permit testing the old producer.
        source=source.replace('/home/khalid/.npm-global/bin',str(root/'bin'))
        run=root/'run.sh';run.write_text(source)
        env=dict(os.environ,CASE_ROOT=str(root),PHASE=phase,BALOOT_BIN_DIR=str(root/'bin'),
                 PILOT_BASELINE_SETUP_TIMEOUT='1',PILOT_BASELINE_CAPACITY_TIMEOUT='1')
        return subprocess.run(['bash',str(run)],env=env,capture_output=True,text=True,timeout=6)

    def test_g090_baseline_uses_prep_workers_and_flutter_resolution(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);flutter=root/'flutter';(flutter/'bin').mkdir(parents=True)
            tool=flutter/'bin/flutter';tool.write_text('#!/bin/sh\n');tool.chmod(0o755)
            with patch.dict(os.environ,FLUTTER_ROOT=str(flutter)):
                r=self.run_case(root)
            self.assertEqual(r.returncode,0,r.stderr)
            env=json.loads((root/'gate-env.json').read_text())
            self.assertEqual(env['workers'],'3')
            self.assertTrue(env['path'].startswith(str(flutter/'bin')+':'+str(flutter/'bin/cache/dart-sdk/bin')+':'))
            self.assertTrue(env['held'])

    def test_g096_capacity_has_own_bound_and_releases_pr_lock(self):
        with tempfile.TemporaryDirectory() as td:
            r=self.run_case(td,phase='capacity')
            self.assertNotEqual(r.returncode,0)
            self.assertEqual((Path(td)/'capacity-lock').read_text(),'released')
            self.assertEqual(json.loads((Path(td)/'baloot-state/main-baseline-last-attempt.json').read_text())['stage'],'capacity')

    def test_g096_stalled_setup_is_bounded_and_never_runs_gate(self):
        with tempfile.TemporaryDirectory() as td:
            r=self.run_case(td,phase='setup')
            self.assertNotEqual(r.returncode,0)
            self.assertFalse((Path(td)/'gate-env.json').exists())
            self.assertEqual((Path(td)/'setup-lock').read_text(),'released')

    def test_g090_default_configuration_matches_prep_and_preserves_identity_differences(self):
        tools=Path(os.environ.get('PILOT_TEST_TOOLS_ROOT','/home/khalid/work/devtools3-wt'))/'devtools'
        sys.path.insert(0,str(tools))
        import gate_speed
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            # An absent governor uses the same default four workers as local_gate.
            r=self.run_case(root,workers=None)
            self.assertEqual(r.returncode,0,r.stderr)
            baseline=json.loads((root/'gate-env.json').read_text())
            with patch.dict(os.environ,PATH=baseline['path'],VITEST_MAX_WORKERS=baseline['workers']):
                before=gate_speed.environment_identity(root/'repo')
                with patch.dict(os.environ,VITEST_MAX_WORKERS='2'):
                    self.assertNotEqual(before,gate_speed.environment_identity(root/'repo'))
                self.assertEqual(before,gate_speed.environment_identity(root/'repo'))

    def test_g096_busy_pr_lock_defers_without_setup_or_gate(self):
        import fcntl
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            with (root/'.gate.lock').open('a') as lock:
                fcntl.flock(lock,fcntl.LOCK_EX)
                r=self.run_case(root)
            self.assertEqual(r.returncode,0,r.stderr)
            self.assertFalse((root/'gate-env.json').exists())
            self.assertFalse((root/'setup-lock').exists())
