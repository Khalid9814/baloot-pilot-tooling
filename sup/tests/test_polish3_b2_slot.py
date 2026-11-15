"""Offline behavioral probes for B2 merge-slot repairs; no live transports."""
import json; from sup.checks.baloot_source import read_baloot
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

REAL_ROOT=Path(__file__).resolve().parents[2]
ROOT=Path(os.environ.get('POLISH3_B2_SOURCE_ROOT',REAL_ROOT))
HEAD='a'*40


def function(name):
    text=read_baloot(ROOT/'baloot.sh')
    return name+'() {'+text.split(name+'() {',1)[1].split('\n}\n',1)[0]+'\n}\n'


class Disposition(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);(self.root/'sup').mkdir()
        (self.root/'sup/gh-status.sh').write_text('exit 1\n')
        (self.root/'current').write_text('7 run\n');(self.root/'reviewed').write_text(HEAD)
        (self.root/'failure').write_text('concrete failure\n')
        from sup.tests.c2_fixture_runtime import install
        install(self.root/'sup')
        import shutil
        for name in ('publication_fence.py','primary_evidence.py'):
            shutil.copyfile(REAL_ROOT/'sup'/name,self.root/'sup'/name)
        (self.root/'bin').mkdir()
        gh=self.root/'bin/gh'
        gh.write_text('''#!/bin/bash
case "$*" in
  api*) echo '{"state":"open","head":{"sha":"'''+HEAD+'''"}}';;
  'pr edit '*) [ "$FAIL" != label ] || exit 1; touch "$FIXTURE/label";;
  *) exit 88;;
esac
''')
        gh.chmod(0o755)

    def call(self,fail='',retry=False):
        code=function('send_back')
        if retry:code+=function('slot_disposition_retry')
        code+='''
S=$FIXTURE; D=$FIXTURE; R=fixture/repo; pr=7
log(){ echo "$*" >> "$S/log"; }
gh(){
  case "$*" in
    *'--json headRefOid'*) echo "'''+HEAD+'''";;
    *'--json isDraft --jq'*) [ -e "$S/draft" ] && echo true || echo false;;
    *'--json isDraft,headRefOid,labels'*) [ "$FAIL" != crash ] || kill -KILL "$$"; [ -e "$S/draft" ] && [ -e "$S/label" ] && echo true || echo false;;
    'pr ready '*) [ "$FAIL" != draft ] || return 1; touch "$S/draft";;
    'pr edit '*) [ "$FAIL" != label ] || return 1; touch "$S/label";;
    api*) return 0;;
  esac
}
'''
        code+=('slot_disposition_retry\n' if retry else 'send_back review "$S/failure" "'+HEAD+'"\n')
        return subprocess.run(['bash','-c',code],env=dict(os.environ,FIXTURE=str(self.root),FAIL=fail,PATH=str(self.root/'bin')+os.pathsep+os.environ['PATH']),capture_output=True,text=True,timeout=5)

    def test_G012_draft_failure_preserves_slot_and_retry_intent(self):
        self.call('draft')
        self.assertTrue((self.root/'current').exists())
        self.assertTrue((self.root/'slot-disposition-7').is_dir())
        self.assertTrue((self.root/'ESCALATE-disposition-7').exists())

    def test_G012_label_failure_recovers_after_restart(self):
        self.call('label')
        self.assertTrue((self.root/'current').exists())
        self.assertFalse((self.root/'label').exists())
        result=self.call(retry=True)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertFalse((self.root/'current').exists())
        self.assertFalse((self.root/'slot-disposition-7').exists())
        self.assertIn('concrete failure',(self.root/'evidence-7.md').read_text())

    def test_G012_success_verifies_disposition_before_releasing(self):
        result=self.call()
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertTrue((self.root/'draft').exists())
        self.assertTrue((self.root/'label').exists())
        self.assertFalse((self.root/'current').exists())

    def test_G012_crash_after_remote_mutations_reconciles_persisted_intent(self):
        result=self.call('crash')
        self.assertEqual(result.returncode,-9)
        self.assertTrue((self.root/'current').exists())
        self.assertTrue((self.root/'slot-disposition-7').is_dir())
        result=self.call(retry=True)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertFalse((self.root/'current').exists())


class Checkout(unittest.TestCase):
    def setUp(self):
        import sys
        sys.path.insert(0,str(REAL_ROOT/'sup'))
        sys.path.insert(0,str(ROOT/'sup'))
        import merge_slot
        self.slot=merge_slot
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.repo=Path(self.tmp.name)/'repo';self.repo.mkdir()
        self.git('init','-q','-b','main');self.git('config','user.name','fixture');self.git('config','user.email','fixture@example.test')
        (self.repo/'file').write_text('initial');self.git('add','.');self.git('commit','-qm','fixture')
        self.head=self.git('rev-parse','HEAD').strip();self.git('branch','topic')
        self.git('remote','add','origin',str(self.repo))
        self.row=dict(number=7,state='open',head=dict(ref='topic',sha=self.head,repo=dict(full_name=self.slot.REPO)),
                      base=dict(ref='main',sha=self.head,repo=dict(full_name=self.slot.REPO)))

    def git(self,*args):
        p=subprocess.run(['git','-C',str(self.repo),*args],capture_output=True,text=True,timeout=5)
        if p.returncode:raise ValueError(p.stderr)
        return p.stdout

    def invoke(self,fail=None,moved=False):
        from unittest.mock import patch
        def git(repo,*args):
            if args[0]==fail:raise ValueError('injected '+fail+' failure')
            return self.git(*args)
        calls=0
        def transport(argv):
            nonlocal calls
            calls+=1
            row=json.loads(json.dumps(self.row))
            if moved and calls>1:row['head']['sha']='c'*40
            return json.dumps(row)
        with patch.object(self.slot,'run',side_effect=transport),patch.object(self.slot,'git',side_effect=git):
            return self.slot.checkout_candidate(self.repo,7)

    def test_G057_failed_fetch_or_checkout_never_admits_main(self):
        for op in ('fetch','checkout'):
            with self.subTest(op=op),self.assertRaises(ValueError):self.invoke(fail=op)
            self.assertEqual(self.git('branch','--show-current').strip(),'main')

    def test_G057_changed_remote_head_refuses_checkout_admission(self):
        with self.assertRaises(ValueError):self.invoke(moved=True)

    def test_G057_verified_topic_head_is_admitted(self):
        self.assertEqual(self.invoke(),('topic',self.head))
        self.assertEqual(self.git('branch','--show-current').strip(),'topic')

class FinalRefresh(unittest.TestCase):
    def setUp(self):
        import sys
        sys.path.insert(0,str(REAL_ROOT/'sup'))
        sys.path.insert(0,str(ROOT/'sup'))
        import merge_slot
        self.slot=merge_slot
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);(self.root/'MERGE_APPROVED').touch()
        from sup.tests.test_polish2_b3_slot import target
        self.row=target();self.changed='';self.reads=[]
        from sup.tests.ci_fixture import install
        self.checks=install(self.root,HEAD,context='quality')

    def check(self):
        from unittest.mock import patch
        def run(argv):
            self.reads.append(argv)
            if argv[0]=='bash':return self.checks.replace('\tcompleted\tsuccess\t','\tcompleted\tfailure\t') if self.changed=='checks' else self.checks
            if '/rules/branches/main' in str(argv):return '["quality"]'
            if '/issues?state=open' in str(argv):return '[]'
            if any('merge_enforcement.py' in str(a) for a in argv):
                if self.changed in ('sources','owner'):raise ValueError('revoked '+self.changed)
                return ''
            return json.dumps(self.row)
        def git(repo,*args):
            return {'HEAD':HEAD,'--abbrev-ref':'topic','origin/main':'b'*40}.get(args[1],HEAD)
        with patch.object(self.slot,'run',side_effect=run),patch.object(self.slot,'git',side_effect=git),\
             patch.object(self.slot,'pages',return_value=[]),\
             patch.object(self.slot,'review_pass',side_effect=lambda *a:self.changed!='review'),\
             patch.object(self.slot,'threads_resolved',return_value=True),\
             patch('merge_producer.bot_verdict',side_effect=lambda *a:'none' if self.changed=='bot' else 'clean'),\
             patch('main_health.observe',return_value=dict(state='green')):
            self.slot.final_authorization(self.root,7,HEAD,repo='/fixture/repo',base='b'*40)

    def test_G005_candidate_mutations_after_global_work_refuse_put(self):
        for family in ('checks','review','bot','sources','owner'):
            self.changed=family
            with self.subTest(family=family),self.assertRaises(ValueError):self.check()

    def test_G005_unchanged_snapshot_refreshes_existing_enforcement(self):
        self.check()
        self.assertTrue(any('merge_enforcement.py' in str(a) and 'merge' in a for a in self.reads))
        self.assertFalse(any('--require-completion' in a for a in self.reads))

class Rerun(unittest.TestCase):
    def setUp(self):
        from unittest.mock import patch
        live=patch.dict(os.environ,BALOOT2_SHADOW='0');live.start();self.addCleanup(live.stop)
        import sys
        sys.path.insert(0,str(REAL_ROOT/'sup'))
        sys.path.insert(0,str(ROOT/'sup'))
        import merge_slot
        self.slot=merge_slot
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.attempt=1;self.posts=0;self.busy=False;self.failed=False;self.confirm=True
        self.diagnosis=self.root/'diagnosis.txt'
        self.diagnosis.write_text('Retained run 10 attempt 1 job 30 quality timeout; diagnose transient runner termination before the authorized single retry.\n')

    def transport(self,argv):
        if '/attempts/' in str(argv) and '/jobs?' in str(argv):
            return json.dumps([dict(jobs=[dict(id=30,run_id=10,run_attempt=1,name='quality',status='completed',conclusion='timed_out')])])
        if argv[-1]=='--slurp':
            if self.failed=='inventory':raise ValueError('unreadable busy state')
            return json.dumps([dict(workflow_runs=[dict(status='in_progress')] if self.busy else [])])
        if argv[:3]==['gh','api','-X']:
            self.posts+=1
            if self.failed:raise ValueError('rerun response lost')
            if self.confirm:self.attempt+=1
            return ''
        return json.dumps(dict(id=10,workflow_id=20,head_sha=HEAD,event='pull_request',status='completed',run_attempt=self.attempt))

    def invoke(self):
        from unittest.mock import patch
        with patch.object(self.slot,'run',side_effect=self.transport):return self.slot.controlled_rerun(self.root,7,HEAD,[10],diagnosis_file=self.diagnosis)

    def test_G065_unreadable_or_busy_inventory_never_requests_rerun(self):
        for failed,busy in [('inventory',False),(False,True)]:
            self.failed=failed;self.busy=busy
            with self.subTest(failed=failed,busy=busy),self.assertRaises(ValueError):self.invoke()
        self.assertEqual(self.posts,0)
        self.assertFalse((self.root/f'timeout-rerun-{HEAD}').exists())

    def test_G065_failed_initiation_retains_intent_without_spending_retry(self):
        self.failed=True
        with self.assertRaises(ValueError):self.invoke()
        self.assertFalse((self.root/f'timeout-rerun-{HEAD}').exists())
        self.assertTrue((self.root/f'timeout-rerun-intent-{HEAD}.json').exists())
        self.failed=False
        with self.assertRaises(ValueError):self.invoke()
        self.assertEqual(self.posts,1,'an uncertain accepted request must never be sent twice')

    def test_G065_confirmation_after_restart_consumes_exact_attempt_once(self):
        self.confirm=False
        with self.assertRaises(ValueError):self.invoke()
        self.attempt=2
        self.invoke();self.invoke()
        self.assertEqual(self.posts,1)
        receipt=json.loads((self.root/f'timeout-rerun-{HEAD}').read_text())
        self.assertEqual(receipt['runs'][0]['confirmed_attempt'],2)

    def test_G065_confirmed_request_records_actual_attempt(self):
        self.invoke()
        self.assertEqual(self.posts,1)
        receipt=json.loads((self.root/f'timeout-rerun-{HEAD}').read_text())
        self.assertEqual(receipt['runs'][0]['attempt'],1)
        self.assertEqual(receipt['runs'][0]['confirmed_attempt'],2)
