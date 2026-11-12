"""Immutable attempt cache and fixture write-boundary regressions."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

JUDGE=Path(__file__).resolve().parents[1]/'checks-judge.sh'


class Checks(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.home=self.root/'operator-home';self.home.mkdir()
        self.isolated=self.root/'test';self.isolated.mkdir()
        gh=self.root/'gh'
        gh.write_text('''#!/usr/bin/env python3
import os,sys
from pathlib import Path
root=Path(os.environ['CASE']);args=sys.argv[1:]
endpoint=next(x for x in args if x.startswith('repos/'))
with (root/'calls').open('a') as f:f.write(endpoint+'\\n')
if '/actions/runs?' in endpoint:
 count=int((root/'reads').read_text())+1 if (root/'reads').exists() else 1
 (root/'reads').write_text(str(count))
 attempt=2 if os.environ.get('PARTIAL')=='1' else 1
 if os.environ.get('RACE')=='1' and count%2==0:attempt+=1
 print('7\\t9\\tpull_request\\t2026-11-12T00:00:00Z\\tcompleted\\tsuccess\\tQuality\\tu\\t'+str(attempt))
elif '/jobs?' in endpoint:
 if os.environ.get('JOB_ERROR')=='1':sys.exit(1)
 import json,subprocess
 status='in_progress' if os.environ.get('PENDING')=='1' else 'completed'
 attempt=int(endpoint.split('/attempts/')[1].split('/')[0]) if '/attempts/' in endpoint else 99
 name='quality' if attempt==1 else 'other'
 if attempt==99:name='WRONG MUTABLE LATEST'
 observed=99 if os.environ.get('WRONG_ATTEMPT')=='1' else attempt
 data={'jobs':[dict(id=100+attempt,check_run_url='https://api.github.com/check-runs/'+str(200+attempt),name=name,status=status,conclusion='success',html_url='job'+str(attempt),run_id=7,run_attempt=observed)]}
 result=subprocess.run(['jq','-r',args[args.index('--jq')+1]],input=json.dumps(data),text=True)
 sys.exit(result.returncode)
elif '/check-runs?' in endpoint:print((root/'checks.json').read_text() if (root/'checks.json').exists() else '[]')
elif '/statuses?' in endpoint:pass
else:sys.exit(5)
''');gh.chmod(0o755)
        self.env=dict(os.environ,PATH=str(self.root)+':'+os.environ['PATH'],HOME=str(self.home),
                      PILOT_TEST_ROOT=str(self.isolated),CASE=str(self.root))

    def judge(self,**env):
        return subprocess.run(['bash',str(JUDGE),'a'*40],env=dict(self.env,**env),text=True,capture_output=True,timeout=10)

    def test_G054_exact_attempt_endpoint_and_cache_hit_equivalence(self):
        first=self.judge();self.assertEqual(first.returncode,0,first.stderr)
        self.assertNotIn('WRONG MUTABLE',first.stdout)
        second=self.judge();self.assertEqual((second.returncode,second.stdout),(0,first.stdout),second.stderr)
        calls=(self.root/'calls').read_text().splitlines()
        self.assertEqual(sum('/attempts/1/jobs?' in c for c in calls),1,calls)
        self.assertFalse(any('filter=latest' in c for c in calls),calls)

    def test_G054_partial_rerun_retains_jobs_not_rerun(self):
        r=self.judge(PARTIAL='1');self.assertEqual(r.returncode,0,r.stderr)
        self.assertIn(' / quality\tcompleted\tsuccess',r.stdout)
        self.assertIn(' / other\tcompleted\tsuccess',r.stdout)

    def test_G054_inventory_race_refuses_misattributed_authority(self):
        r=self.judge(RACE='1');self.assertEqual(r.returncode,2,r.stderr)
        for path in self.isolated.rglob('*.tsv'):
            self.assertNotIn('WRONG MUTABLE',path.read_text())
        self.assertEqual(self.judge().returncode,0)

    def test_G054_pending_and_failed_reads_do_not_pollute_cache(self):
        for env in ({'JOB_ERROR':'1'},{'PENDING':'1'}):
            r=self.judge(**env)
            if 'JOB_ERROR' in env:self.assertEqual(r.returncode,2)
            else:self.assertIn('in_progress',r.stdout)
            self.assertFalse(list(self.isolated.rglob('*.tsv')))
        self.assertEqual(self.judge().returncode,0)

    def test_G057_cache_never_uses_operator_home_in_an_isolated_run(self):
        r=self.judge();self.assertEqual(r.returncode,0,r.stderr)
        self.assertFalse(list(self.home.rglob('*')))
        self.assertTrue(list(self.isolated.rglob('*.tsv')))

    def test_G054_mismatched_job_attempt_refuses_without_cache(self):
        r=self.judge(WRONG_ATTEMPT='1')
        self.assertEqual(r.returncode,2,r.stderr)
        self.assertFalse(list(self.isolated.rglob('*.tsv')))

    def test_large_paginated_checks_preserve_job_producer_and_outcome(self):
        # GitHub's output/annotations can exceed Linux's per-argument limit.
        # Keep the matching check on page two so all pages must be consumed.
        (self.root/'checks.json').write_text(json.dumps([dict(id=999,app=dict(slug='github-actions'),output=dict(text='x'*200000))])+'\n'+
            json.dumps([dict(id=201,head_sha='a'*40,app=dict(id=15368,slug='github-actions'))]))
        result=self.judge()
        self.assertEqual(result.returncode,0,result.stderr)
        row=result.stdout.strip().split('\t')
        self.assertEqual(row[:4],['Quality (pull_request) / quality','completed','success','job1'])
        meta=json.loads(row[4])
        self.assertEqual((meta['app_id'],meta['check_id'],meta['job_id'],meta['head']),
                         (15368,201,101,'a'*40))
        self.assertEqual(self.judge().stdout,result.stdout)

    def test_malformed_checks_page_still_fails_closed(self):
        for text in ('not JSON','{}','[]\nnull'):
            with self.subTest(text=text):
                (self.root/'checks.json').write_text(text)
                self.assertEqual(self.judge().returncode,2)
