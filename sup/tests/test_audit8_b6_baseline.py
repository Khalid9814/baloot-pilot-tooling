"""Run the actual baseline shell in a disposable pilot with fake external tools."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SUP=Path(__file__).resolve().parents[1]
SHA='a'*40


class Baseline(unittest.TestCase):
    def run_baseline(self,root,api_rc=0,gate_rc=0,setup_valid=True):
        d=Path(root); (d/'baloot-state').mkdir();(d/'sup').mkdir();(d/'bin').mkdir();(d/'baloot-runs').mkdir()
        previous=json.dumps({'main_sha':'b'*40,'steps':{'old':1}})
        (d/'baloot-state/main-baseline.json').write_text(previous)
        (d/'nm-cache.sh').write_text('#!/bin/bash\n[ "$2" != api ] || exit "${B6_API_RC:-0}"\n')
        (d/'sup/capacity.sh').write_text('exit 0\n')
        (d/'sup/main-known-auto.py').write_text('print("fixture")\n')
        fake=d/'bin/gh';fake.write_text('#!/bin/bash\nmkdir -p "$4/apps/api"\n');fake.chmod(0o755)
        fake=d/'bin/git';fake.write_text('#!/bin/bash\nprintf "%s\\n" '+SHA+'\n');fake.chmod(0o755)
        runner=d/'fake-gate.py'
        runner.write_text('''import fcntl,json,os
from pathlib import Path
root=Path(os.environ['B6_ROOT']); (root/'gate-ran').touch()
f=(root/'.gate.lock').open('a')
try:
 fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB); lock=False
except BlockingIOError: lock=True
(root/'lock-held').write_text(str(lock))
Path(os.environ['BALOOT_GATE_BASELINE_OUT']).write_text(json.dumps(dict(main_sha='''+repr(SHA)+''',setup_valid=os.environ['B6_SETUP_VALID']=='1',complete=True,steps={'verify':int(os.environ['B6_GATE_RC'])})))
raise SystemExit(int(os.environ['B6_GATE_RC']))
''')
        source=Path(os.environ.get('B6_BASELINE_SOURCE',SUP/'main-baseline.sh')).read_text().replace('/home/khalid/work/baloot-autopilot3',str(d)).replace('/home/khalid/work/codex-tasks/devtools/gate_slot_run.py',str(runner)).replace('/usr/lib/postgresql/18/bin','/nonexistent/b6-pg')
        source=source.replace('export PATH=/home/khalid/.npm-global/bin:/usr/local/bin:/usr/bin:/bin','export PATH="'+str(d/'bin')+':/usr/bin:/bin"')
        script=d/'run.sh';script.write_text(source)
        env=dict(os.environ,B6_ROOT=str(d),B6_API_RC=str(api_rc),B6_GATE_RC=str(gate_rc),B6_SETUP_VALID=str(int(setup_valid)))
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


if __name__=='__main__': unittest.main()
