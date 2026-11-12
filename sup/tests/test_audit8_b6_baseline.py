"""Run the actual baseline shell in a disposable pilot with fake external tools."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest

SUP=Path(__file__).resolve().parents[1]
SHA='a'*40


class Baseline(unittest.TestCase):
    def run_baseline(self,root,api_rc=0,gate_rc=0,setup_valid=True,prior=None,level='green',hung=False,reset=True,capacity_drop=False):
        d=Path(root)
        for name in ('baloot-state','sup','bin','baloot-runs'): (d/name).mkdir(exist_ok=True)
        previous=json.dumps({'main_sha':'b'*40,'steps':{'old':1}})
        if reset: (d/'baloot-state/main-baseline.json').write_text(previous)
        if prior is not None:
            (d/'baloot-state/main-baseline-last-attempt.json').write_text(json.dumps(prior))
            (d/'baloot-state/ESCALATE-main-baseline').write_text('previous killed baseline')
        shutil.copyfile(SUP/'governor_snapshot.py',d/'sup/governor_snapshot.py')
        load=d/'baloot-state/load-level'
        if level is None: load.unlink(missing_ok=True)
        else:
            slots,workers={'green':(5,4),'yellow':(3,3),'red':(2,2)}[level if level!='stale' else 'green']
            now=int(time.time())-(600 if level=='stale' else 0)
            load.write_text(f'LEVEL={level if level!="stale" else "green"}\nSLOTS={slots}\nVITEST_WORKERS={workers}\nUPDATED={now}\nSINCE={now}\nGENERATION={"a"*32}\n')
        (d/'nm-cache.sh').write_text('''#!/bin/bash
if [ "$2" = api ]; then
  if [ "${B6_CAPACITY_DROP:-0}" = 1 ]; then
    sed -i 's/LEVEL=green/LEVEL=red/;s/SLOTS=5/SLOTS=2/;s/VITEST_WORKERS=4/VITEST_WORKERS=2/' "$B6_ROOT/baloot-state/load-level"
  fi
  exit "${B6_API_RC:-0}"
fi
''')
        (d/'sup/capacity.sh').write_text('exit 0\n')
        (d/'sup/main-known-auto.py').write_text('print("fixture")\n')
        fake=d/'bin/gh';fake.write_text('#!/bin/bash\nmkdir -p "$4/apps/api"\n');fake.chmod(0o755)
        fake=d/'bin/git';fake.write_text('#!/bin/bash\nprintf "%s\\n" '+SHA+'\n');fake.chmod(0o755)
        runner=d/'fake-gate.py'
        runner.write_text('''import fcntl,json,os,subprocess,sys
from pathlib import Path
root=Path(os.environ['B6_ROOT']); (root/'gate-ran').touch()
with (root/'gate-count').open('a') as count: count.write('gate\\n')
f=(root/'.gate.lock').open('a')
try:
 fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB); lock=False
except BlockingIOError: lock=True
(root/'lock-held').write_text(str(lock))
if os.environ['B6_HUNG']=='1':
 child=subprocess.Popen(sys.argv[2:],start_new_session=True)
 raise SystemExit(child.wait())
Path(os.environ['BALOOT_GATE_BASELINE_OUT']).write_text(json.dumps(dict(main_sha='''+repr(SHA)+''',setup_valid=os.environ['B6_SETUP_VALID']=='1',complete=True,steps={'verify':int(os.environ['B6_GATE_RC'])})))
raise SystemExit(int(os.environ['B6_GATE_RC']))
''')
        source=Path(os.environ.get('B6_BASELINE_SOURCE',SUP/'main-baseline.sh')).read_text().replace('/home/khalid/work/baloot-autopilot3',str(d)).replace('/home/khalid/work/codex-tasks/devtools/gate_slot_run.py',str(runner)).replace('/usr/lib/postgresql/18/bin','/nonexistent/b6-pg')
        source=source.replace('export PATH=/home/khalid/.npm-global/bin:/usr/local/bin:/usr/bin:/bin','export PATH="'+str(d/'bin')+':/usr/bin:/bin"')
        if hung:
            # Exercise real GNU timeout groups at a short scale, including a
            # child that ignores TERM. Never run the live gate/slot machinery.
            hang=d/'hung.py'
            hang.write_text('import os,signal,time\nfrom pathlib import Path\nsignal.signal(signal.SIGTERM,signal.SIG_IGN)\nPath(os.environ["B6_ROOT"],"hung-pid").write_text(str(os.getpid()))\ntime.sleep(60)\n')
            source=source.replace('3660 /usr/bin/python3','4 /usr/bin/python3').replace('-k 45','-k 2').replace('-k 5 3600','-k 1 1')
            source=source.replace('/home/khalid/work/codex-tasks/devtools/gate.py',str(hang))
        script=d/'run.sh';script.write_text(source)
        env=dict(os.environ,B6_ROOT=str(d),B6_API_RC=str(api_rc),B6_GATE_RC=str(gate_rc),B6_SETUP_VALID=str(int(setup_valid)),B6_HUNG=str(int(hung)),B6_CAPACITY_DROP=str(int(capacity_drop)))
        p=subprocess.run(['bash',str(script)],env=env,text=True,capture_output=True,timeout=8)
        return p,d,previous

    def test_f103_api_install_failure_keeps_previous_valid_baseline(self):
        with tempfile.TemporaryDirectory() as d:
            p,root,previous=self.run_baseline(d,api_rc=19)
            self.assertNotEqual(p.returncode,0)
            self.assertEqual((root/'baloot-state/main-baseline.json').read_text(),previous)
            self.assertFalse((root/'gate-ran').exists())

    def test_f103_failed_gate_prerequisites_cannot_publish_failure_exemptions(self):
        with tempfile.TemporaryDirectory() as d:
            p,root,previous=self.run_baseline(d,gate_rc=1,setup_valid=False)
            self.assertNotEqual(p.returncode,0)
            self.assertEqual((root/'baloot-state/main-baseline.json').read_text(),previous)

    def test_f094_baseline_holds_reservation_through_gate(self):
        with tempfile.TemporaryDirectory() as d:
            p,root,_=self.run_baseline(d)
            self.assertEqual(p.returncode,0,p.stderr); self.assertEqual((root/'lock-held').read_text(),'True')

    def test_f104_failed_gate_has_durable_infra_alert_and_attempt(self):
        with tempfile.TemporaryDirectory() as d:
            p,root,_=self.run_baseline(d,gate_rc=124)
            alerts=list((root/'baloot-state').glob('ESCALATE-*baseline*'))
            self.assertTrue(alerts)
            status=json.loads((root/'baloot-state/main-baseline-last-attempt.json').read_text())
            self.assertEqual(status['rc'],124);self.assertEqual(status['stage'],'gate')
            self.assertTrue(Path(status['logs']).is_dir())

    def test_f101_non_database_baseline_does_not_provision_pg(self):
        source=Path(os.environ.get('B6_BASELINE_SOURCE',SUP/'main-baseline.sh')).read_text()
        for token in ['initdb','pg_ctl','createdb','db:migrate:deploy','DATABASE_URL=']:
            self.assertNotIn(token,source)

    def test_first_kill_retains_baseline_and_schedules_retry_without_alert(self):
        for rc in (137,):
            with self.subTest(rc=rc), tempfile.TemporaryDirectory() as d:
                p,root,previous=self.run_baseline(d,gate_rc=rc)
                self.assertEqual(p.returncode,rc,p.stderr)
                self.assertEqual((root/'baloot-state/main-baseline.json').read_text(),previous)
                receipt=json.loads((root/'baloot-state/main-baseline-retry.json').read_text())
                self.assertEqual(receipt['killed_attempts'],1)
                self.assertTrue(receipt['retry_pending'])
                self.assertFalse((root/'baloot-state/ESCALATE-main-baseline').exists())

    def test_retry_waits_for_fresh_green_governor_then_succeeds(self):
        with tempfile.TemporaryDirectory() as d:
            _,root,_=self.run_baseline(d,gate_rc=137)
            original=(root/'baloot-state/main-baseline-retry.json').read_text()
            for level in ('yellow','red','stale',None):
                with self.subTest(level=level):
                    p,_,_=self.run_baseline(d,level=level,reset=False)
                    self.assertEqual(p.returncode,0,p.stderr)
                    self.assertEqual((root/'gate-count').read_text().splitlines(),['gate'])
                    self.assertEqual((root/'baloot-state/main-baseline-retry.json').read_text(),original)
            p,_,_=self.run_baseline(d,reset=False)
            self.assertEqual(p.returncode,0,p.stderr)
            self.assertEqual(len((root/'gate-count').read_text().splitlines()),2)
            self.assertFalse((root/'baloot-state/main-baseline-retry.json').exists())
            self.assertFalse((root/'baloot-state/ESCALATE-main-baseline').exists())

    def test_second_kill_escalates_and_does_not_retry_same_head_again(self):
        with tempfile.TemporaryDirectory() as d:
            self.run_baseline(d,gate_rc=137)
            p,root,previous=self.run_baseline(d,gate_rc=137,reset=False)
            self.assertEqual(p.returncode,137,p.stderr)
            self.assertEqual((root/'baloot-state/main-baseline.json').read_text(),previous)
            receipt=json.loads((root/'baloot-state/main-baseline-retry.json').read_text())
            self.assertEqual(receipt['killed_attempts'],2)
            self.assertFalse(receipt['retry_pending'])
            alert=(root/'baloot-state/ESCALATE-main-baseline').read_text()
            self.assertIn('rc=137',alert)
            self.run_baseline(d,reset=False)
            self.assertEqual(len((root/'gate-count').read_text().splitlines()),2)
            self.assertEqual((root/'baloot-state/ESCALATE-main-baseline').read_text(),alert)

    def test_existing_kill_is_adopted_and_survives_setup_failure(self):
        with tempfile.TemporaryDirectory() as d:
            prior=dict(stage='gate',rc=137,head=SHA,logs='original diagnostics')
            p,root,_=self.run_baseline(d,prior=prior,api_rc=19)
            self.assertNotEqual(p.returncode,0)
            self.assertEqual(json.loads((root/'baloot-state/main-baseline-retry.json').read_text())['killed_attempts'],1)
            p,_,_=self.run_baseline(d,gate_rc=137,reset=False)
            self.assertEqual(p.returncode,137)
            self.assertTrue((root/'baloot-state/ESCALATE-main-baseline').exists())

    def test_existing_kill_waits_without_leaving_premature_escalation(self):
        with tempfile.TemporaryDirectory() as d:
            prior=dict(stage='gate',rc=137,head=SHA,logs='original diagnostics')
            p,root,_=self.run_baseline(d,prior=prior,level='red')
            self.assertEqual(p.returncode,0,p.stderr)
            self.assertFalse((root/'gate-ran').exists())
            self.assertFalse((root/'baloot-state/ESCALATE-main-baseline').exists())
            self.assertEqual(json.loads((root/'baloot-state/main-baseline-last-attempt.json').read_text()),prior)

    def test_retry_rechecks_capacity_after_setup_without_spending_retry(self):
        with tempfile.TemporaryDirectory() as d:
            self.run_baseline(d,gate_rc=137)
            receipt=(Path(d)/'baloot-state/main-baseline-retry.json').read_text()
            p,root,_=self.run_baseline(d,capacity_drop=True,reset=False)
            self.assertEqual(p.returncode,0,p.stderr)
            self.assertEqual((root/'gate-count').read_text().splitlines(),['gate'])
            self.assertEqual((root/'baloot-state/main-baseline-retry.json').read_text(),receipt)
            p,_,_=self.run_baseline(d,reset=False)
            self.assertEqual(p.returncode,0,p.stderr)
            self.assertEqual(len((root/'gate-count').read_text().splitlines()),2)

    def test_new_main_head_gets_a_fresh_kill_budget(self):
        with tempfile.TemporaryDirectory() as d:
            prior=dict(stage='gate',rc=137,head='c'*40,killed_attempts=2)
            p,root,_=self.run_baseline(d,prior=prior)
            self.assertEqual(p.returncode,0,p.stderr)
            self.assertTrue((root/'gate-ran').exists())
            self.assertFalse((root/'baloot-state/main-baseline-retry.json').exists())

    def test_hang_guard_kills_term_resistant_gate_before_outer_guard(self):
        with tempfile.TemporaryDirectory() as d:
            started=time.monotonic()
            p,root,_=self.run_baseline(d,hung=True)
            self.assertEqual(p.returncode,137,p.stderr)
            self.assertLess(time.monotonic()-started,5)
            log=next((root/'baloot-runs').glob('baseline.*/gate.log')).read_text()
            self.assertIn('sending signal TERM',log)
            self.assertIn('sending signal KILL',log)
            pid=int((root/'hung-pid').read_text())
            proc=Path(f'/proc/{pid}/stat')
            self.assertTrue(not proc.exists() or proc.read_text().split()[2]=='Z','hung gate is still executing')


if __name__=='__main__': unittest.main()
