"""Run the actual CI adjudicator against an offline transport."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
SUP=Path(__file__).resolve().parents[1]


class Checks(unittest.TestCase):
    def judge(self,checks,projection=None):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'checks.json').write_text(json.dumps(dict(check_runs=checks)))
            gh=root/'gh';gh.write_text('''#!/usr/bin/env python3
import json,os,subprocess,sys
args=sys.argv[1:]; endpoint=args[1]
if '/check-runs?' in endpoint and 'CHECK_PROJECTION' in os.environ:
 print(os.environ['CHECK_PROJECTION']);sys.exit(0)
if '/check-runs?' in endpoint:
 data=json.load(open(os.environ['FIXTURE']+'/checks.json'))
elif '/statuses?' in endpoint: data=[]
else: data={'workflow_runs':[]}
if '--jq' in args:
 p=subprocess.run(['jq','-r',args[args.index('--jq')+1]],input=json.dumps(data),text=True,capture_output=True)
 print(p.stdout,end='');sys.exit(p.returncode)
print(json.dumps([data]) if '--slurp' in args else json.dumps(data))
''');gh.chmod(0o755)
            env=dict(os.environ,PATH=tmp+':'+os.environ['PATH'],FIXTURE=tmp)
            if projection is not None:env['CHECK_PROJECTION']=projection
            return subprocess.run(['bash',str(SUP/'checks-judge.sh'),'a'*40],env=env,capture_output=True,text=True,timeout=10)

    def check(self,id,status='completed',conclusion='success',start='2026-11-12T11:00:00Z'):
        return dict(id=id,app=dict(id=8,slug='vendor'),name='quality',status=status,conclusion=conclusion,
                    html_url=f'https://example.test/{id}',started_at=start,check_suite=dict(id=4,head_sha='a'*40))

    def test_G010_delayed_old_success_cannot_erase_newer_failure(self):
        result=self.judge([self.check(10),self.check(11,conclusion='failure',start='2026-11-12T10:00:00Z')])
        self.assertTrue(result.returncode==2 or '\tfailure\t' in result.stdout,result.stdout)

    def test_G010_absent_start_and_ambiguous_identity_are_unreadable(self):
        result=self.judge([self.check(10,start=None),self.check(11,conclusion='failure')])
        self.assertEqual(result.returncode,2,result.stdout+result.stderr)

    def test_G010_one_external_attempt_keeps_supported_pending_and_success(self):
        for status,conclusion in [('queued',None),('completed','success'),('completed','failure')]:
            result=self.judge([self.check(10,status,conclusion)])
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertIn('vendor / quality\t'+status+'\t'+(conclusion or ''),result.stdout)

    def test_G010_unreadable_page_or_missing_attempt_identity_is_not_success(self):
        for projection in ['', 'null', '{}', 'not JSON']:
            with self.subTest(projection=projection):
                self.assertEqual(self.judge([],projection).returncode,2)
        check=self.check(10);del check['check_suite']
        self.assertEqual(self.judge([check]).returncode,2)
