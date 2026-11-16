import argparse
import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import merge_enforcement as m
from sup.tests.test_plan_enforcement import PN,sl
from sup.tests.plan_lock_fixture import bind as bind_locks
SUP=Path(__file__).resolve().parents[1]

class PlanBoundaries(unittest.TestCase):
    def test_missing_plan_merge_is_never_silent_success(self):
        with tempfile.TemporaryDirectory() as d:
            r=subprocess.run([sys.executable,str(SUP/'merge_enforcement.py'),'merge','--pr','7','--repo',d+'/missing-repo','--state',d+'/state','--plan',d+'/missing-plan'],capture_output=True,text=True)
            self.assertNotEqual(r.returncode,0)
            self.assertIn('UNINSTALLED_PLAN',r.stderr)
            self.assertTrue((Path(d)/'state/enforcement-plan-alert.json').exists())

    def test_install_then_delete_alerts_and_refuses(self):
        import enforce_plan
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'plan';state=Path(d)/'state';path.write_text(json.dumps(dict(slices=[],execution_policy={})))
            enforce_plan.load(path,state);path.unlink()
            with self.assertRaises(ValueError):enforce_plan.load(path,state)
            self.assertEqual(json.loads((state/'enforcement-plan-alert.json').read_text())['severity'],'CRIT')

    def test_installed_adapter_calls_real_env_with_complete_namespace(self):
        # Only external Git/GitHub input is stubbed; the real v53 adapter and Provider execute.
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'plan';state=Path(d)/'state';state.mkdir()
            plan=dict(slices=[sl('S',1)],execution_policy={'completion_records':'v53'},base='a'*40,authority={'status':'APPROVED fixture'},enforcement_status='VERIFIED')
            path.write_text(json.dumps(plan))
            def process(args,**kwargs):
                stdout=('a'*40+'\n') if 'rev-parse' in args else ('a'*40+' refs/heads/main\n') if 'ls-remote' in args else ''
                return subprocess.CompletedProcess(args,0,stdout=stdout,stderr='')
            def gh(state,args):
                if '/pulls/42' in ' '.join(args):return json.dumps(dict(state='open',labels=[dict(name='autopilot:hold')]))
                return '[]'
            from sup.tests.plan_receipt_fixture import Qualification,ROOT
            legacy=[ROOT/Path(p).relative_to(PN.PILOT) for p in PN.RECEIPT_FILES]
            qualification=Qualification(Path(d)/'qualification',path.read_bytes(),legacy=legacy)
            receipt=qualification.write()
            a=argparse.Namespace(state=str(state),repo=d,plan=str(path),receipt=str(receipt))
            with patch.object(m,'TASKS',Path(d)),patch.object(PN,'TASKS',Path(d)),patch.object(PN,'gh',side_effect=gh),patch.object(PN,'fetch_all_merged',return_value=[]),patch.object(PN.subprocess,'run',side_effect=process),qualification.activate(PN):
                env=m.plan_environment(a,plan,pn=PN)
                self.assertTrue(hasattr(env,'completion'))
                self.assertEqual(env.completion.provider.inputs['plan'],path.read_bytes())
                self.assertEqual(env.completion.provider.inputs['completions'],b'')
                self.assertEqual(env.locks.pr_state(42),'BLOCKED')
                lock=env.locks;lock.now=100000
                lock.acquire('S',['module']);bind_locks(lock,'S',42,state=state);lock.now+=90001
                self.assertTrue(lock.recover());self.assertTrue(lock.blocked)
                self.assertTrue(list(lock.root.glob('*.reminder')))

    def test_watchdog_warn_then_crit_on_plan_loss(self):
        import enforce_plan
        from health_invariants import plan_alerts
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'plan';state=Path(d)/'state'
            self.assertEqual(plan_alerts(state,path)['enforcement-plan'][0],'WARN')
            enforce_plan.load(path,state)
            self.assertEqual(plan_alerts(state,path)['enforcement-plan'][0],'WARN')
            path.write_text(json.dumps(dict(slices=[],execution_policy={})))
            enforce_plan.load(path,state);path.unlink()
            self.assertEqual(plan_alerts(state,path)['enforcement-plan'][0],'CRIT')

    def test_live_pr_state_adapter_reaches_blocked_reminder_and_release(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);state=root/'state';state.mkdir()
            plan=dict(slices=[sl('S',1)],execution_policy={},base='a'*40)
            def process(args,**kwargs):
                stdout=('a'*40+'\n') if 'rev-parse' in args else ('a'*40+' refs/heads/main\n') if 'ls-remote' in args else ''
                return subprocess.CompletedProcess(args,0,stdout=stdout,stderr='')
            def gh(state,args):
                if '/pulls/42' in ' '.join(args):return json.dumps(dict(state='open',labels=[dict(name='autopilot:escalated')]))
                return '[]'
            a=argparse.Namespace(state=str(state),repo=d,prs_json=None,merged_json=None,merged_since=None,plan_obj=plan,agreements=d)
            with patch.object(PN,'TASKS',root),patch.object(PN,'gh',side_effect=gh),patch.object(PN,'fetch_all_merged',return_value=[]),patch.object(PN.subprocess,'run',side_effect=process):
                env=PN.real_env(a);locks=env.locks
                self.assertEqual(locks.pr_state(42),'HARD_LIMIT_REACHED')
                locks.now=100000;locks.acquire('S',['module']);bind_locks(locks,'S',42,state=state);locks.now+=90001
                locks.recover();self.assertTrue(locks.blocked)
                self.assertTrue(list(locks.root.glob('*.reminder')))
                locks.decision=lambda row:True
                self.assertEqual(locks.recover(),[])
