"""B4 gate-speed tests against the separately authorized tooling copy."""
import importlib.util
import json
import os
import subprocess
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

FILE=Path(os.environ.get('B4_GATE_SPEED', str(Path(os.environ.get('PILOT_TEST_TOOLS_ROOT', '/home/khalid/work/codex-tasks')) / 'devtools/gate_speed.py')))
sp=importlib.util.spec_from_file_location('b4_gate_speed',FILE)
gs=importlib.util.module_from_spec(sp);sp.loader.exec_module(gs)

def spec(command, cwd=None, argv=None, label='check'):
    return SimpleNamespace(display=command,cwd=cwd,argv=argv,shell_command=None,env={},label=label,not_applicable=None,unavailable=None)

class SpeedTests(unittest.TestCase):
    def test_f091_mixed_or_unknown_commands_never_area_skip(self):
        for cmd in ('node --test scripts/verify-authoritative-state.test.mjs scripts/important-mobile.test.mjs',
                    'echo verify-authoritative-state.test.mjs',
                    'node --test scripts/verify-authoritative-state.test.mjs && node scripts/mobile.mjs'):
            s=spec(cmd)
            self.assertEqual(gs.area_skip([s],['apps/mobile/a.dart'],None),0)
        s=spec('node --test scripts/verify-authoritative-state.test.mjs',argv=['node','--test','scripts/verify-authoritative-state.test.mjs'])
        self.assertEqual(gs.area_skip([s],['apps/mobile/a.dart'],None),1)

    def baseline(self):
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)/'out'
            with patch.dict(os.environ,BALOOT_GATE_BASELINE_OUT=str(out)):
                gs.write_baseline_out([SimpleNamespace(spec=spec('check'),exit_code=1)],'a'*40)
            return json.loads(out.read_text())

    def test_f080_baseline_rejects_host_or_environment_change(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'baseline'
            with patch.object(gs,'BASELINE_FILE',p):
                data=self.baseline();p.write_text(json.dumps(data)); self.assertTrue(gs.load_baseline())
                with patch.dict(os.environ,BALOOT_HOST='other-host'):
                    self.assertFalse(gs.load_baseline())
                data=self.baseline(); data['environment']='stale';p.write_text(json.dumps(data));self.assertFalse(gs.load_baseline())

    def test_f081_bad_baseline_shapes_codes_and_timestamps_are_ignored(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'baseline'
            with patch.object(gs,'BASELINE_FILE',p):
                valid=self.baseline()
                for change in (dict(created=time.time()+100),dict(created=float('nan')),dict(created=float('inf')),
                               dict(created=10**400),dict(created=0),dict(main_sha='bad'),dict(steps=[]),dict(steps={'check':True}),
                               dict(steps={'check':'1'}),dict(steps={'check':1000})):
                    with self.subTest(change=change):
                        data=dict(valid,**change);p.write_text(json.dumps(data))
                        self.assertFalse(gs.load_baseline())
                        self.assertEqual(gs.preexisting_on_main(data,spec('check'),1),'')

    def test_f078_context_checks_and_unverified_cache_records_are_not_reused(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'repo';p.mkdir()
            subprocess.run(['git','init','-q',str(p)],check=True)
            (p/'input').write_text('fixed input')
            subprocess.run(['git','-C',str(p),'add','input'],check=True)
            subprocess.run(['git','-C',str(p),'-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-qm','fixture'],check=True)
            tree=gs.tree_sha(p)
            with patch.object(gs,'CACHE_DIR',Path(d)/'cache'):
                for cmd in ('git diff --check','git diff --cached --check','python gate.py commit-trailers .'):
                    check=spec(cmd,p);check.cache_safe=True
                    gs.record_pass(tree,check,0)
                    self.assertFalse(gs.cached_pass(tree,check))
                check=spec('pure check',p);check.cache_safe=True
                gs.record_pass(tree,check,0);self.assertTrue(gs.cached_pass(tree,check))
                with patch.dict(os.environ,NODE_OPTIONS='--conditions=other'):
                    self.assertFalse(gs.cached_pass(tree,check))
                check.env={'CHANGED':'1'};self.assertFalse(gs.cached_pass(tree,check))
                check.env={}
                (p/'input').write_text('dirty input')
                self.assertFalse(gs.cached_pass(tree,check))
                (p/'input').write_text('fixed input')
                for f in (Path(d)/'cache').iterdir(): f.write_text('not a successful execution record')
                self.assertFalse(gs.cached_pass(tree,check))

    def test_f092_artifact_side_effects_not_cached_without_prerequisite_label(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d); (p/'package.json').write_text(json.dumps({'scripts':{'test:rule-engine':'npm run build:rule-engine && node --test x.mjs'}}))
            with patch.object(gs,'CACHE_DIR',p/'cache'):
                s=spec('npm run test:rule-engine',p,['npm','run','test:rule-engine'],label='package tests')
                gs.record_pass('tree',s,0)
                self.assertFalse(gs.cached_pass('tree',s))
                s=spec('git diff --cached --check',p,['git','diff','--cached','--check'])
                gs.record_pass('tree',s,0);self.assertFalse(gs.cached_pass('tree',s))

if __name__=='__main__': unittest.main()
