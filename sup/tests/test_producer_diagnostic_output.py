"""Large chooser failures cannot dump full process output into operational logs."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from sup.tests.test_plan_enforcement import sl

SUP=Path(__file__).resolve().parents[1]


class DiagnosticOutput(unittest.TestCase):
    def test_large_configuration_error_retains_full_detail_before_worker_setup(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);state=root/'state';config=root/'config.json'
            key='unsupported_'+'x'*10000;config.write_text(json.dumps({key:'invalid'}))
            result=subprocess.run([sys.executable,str(SUP/'agreement-producer.py'),'--slice-id','S1',
                '--state',str(state),'--config',str(config)],capture_output=True,text=True,timeout=20)
            self.assertEqual(result.returncode,1)
            self.assertLess(len(result.stdout)+len(result.stderr),2000)
            path=state/'agreement-producer-errors'/(hashlib.sha256(b'S1').hexdigest()+'.json')
            self.assertIn(key,json.loads(path.read_text())['reason'])
            self.assertIn(str(path),result.stderr)
            failures=json.loads((state/'agreement-producer-alert.json').read_text())['failures']
            self.assertEqual(failures['S1']['status'],'failed')
            detail=(state/failures['S1']['diagnostic_ref']['path']).read_text()
            self.assertIn(key,json.loads(detail)['reason'])

    def test_direct_cli_failure_retains_full_detail_with_bounded_stderr(self):
        self.failed_chooser(['--slice-id','S1'],'S1')

    def test_advisory_cli_failure_retains_full_detail_with_bounded_stderr(self):
        self.failed_chooser(['--next','1'],'scheduler')

    def failed_chooser(self,mode,key):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);state=root/'state'
            plan=root/'plan.json';plan.write_text(json.dumps(dict(generated='2026-11-10',slices=[sl('S1',1)])))
            chooser=[sys.executable,'-c',"import sys;print('x'*300000);print('failure-tail',file=sys.stderr);sys.exit(2)"]
            command=[sys.executable,str(SUP/'agreement-producer.py'),*mode,
                     '--plan',str(plan),'--state',str(state),'--repo',str(root/'repo'),
                     '--config',str(root/'no-config'),'--plan-next-command-json',json.dumps(chooser)]
            for option in ('completions','agreements','evidence-dir','ledger','chain'):
                command+=['--'+option,str(root/option)]
            result=subprocess.run(command,capture_output=True,text=True,timeout=30)
            self.assertEqual(result.returncode,1,result.stdout+result.stderr[:1000])
            self.assertLess(len(result.stdout)+len(result.stderr),2000)
            path=state/'agreement-producer-errors'/(hashlib.sha256(key.encode()).hexdigest()+'.json')
            error=json.loads(path.read_text())
            self.assertIn('x'*300000,error['reason']);self.assertIn('failure-tail',error['reason'])
            self.assertIn(str(path),result.stderr)
