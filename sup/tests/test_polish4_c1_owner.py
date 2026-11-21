"""Cross-row recorder, actual wake completion and echoed checkpoint regressions."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SUP))
from owner_requests import Requests,publish_question,_deliver
from sup.tests.owner_fixture import write
from sup.tests.test_owner_ledger_chain import CHAIN
from plan_owner import Owner

class OwnerCrossRows(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.env=write(self.root)
        self.checkpoint=Path(self.env['OWNER_CHAIN']+'.checkpoint.json')
    def command(self,command,*extra):
        return subprocess.run([sys.executable,str(SUP/'owner-ledger-chain.py'),command,
            '--ledger',self.env['LEDGER'],'--chain',self.env['OWNER_CHAIN'],
            '--plan',self.env['OWNER_CHAIN_PLAN'],*extra],capture_output=True,text=True,
            env=dict(os.environ,**self.env))
    def echo(self,head):
        result=self.command('checkpoint','--expected-head',head,'--echo-reference','chat:test-owner-visible-checkpoint')
        self.assertEqual(result.returncode,0,result.stderr)
    def extend(self,text):
        ledger=Path(self.env['LEDGER']);ledger.write_text(ledger.read_text()+text+'\n')
        rows=CHAIN.inventory(ledger.read_text(),json.loads(Path(self.env['OWNER_CHAIN_PLAN']).read_text()))
        Path(self.env['OWNER_CHAIN']).write_text(CHAIN.encode(rows));return rows[-1][3]
    def test_G024_real_recorder_single_and_multiline(self):
        # Relocate only deployment literals; run the actual transaction/parser.
        area=self.root/'pilot';(area/'sup').mkdir(parents=True)
        for name in ('owner-ledger-chain.py','safe-edit.py','owner_record.py','plan_owner.py','plan_records.py','plan_branches.py','owner_channel.py'):
            shutil.copy(SUP/name,area/'sup'/name)
        shutil.copytree(SUP/'repair_lifecycle',area/'sup'/'repair_lifecycle',
                        ignore=shutil.ignore_patterns('*.pyc', '__pycache__'))
        script=(SUP/'owner-record.sh').read_text().replace('/home/khalid/work/codex-tasks/claude-ledger.md',self.env['LEDGER']).replace('/home/khalid/work/codex-tasks/owner-answers.chain.tsv',self.env['OWNER_CHAIN'])
        # CLI receives isolated ledger/plan/chain defaults through environment.
        (area/'sup'/'owner-record.sh').write_text(script)
        for question,answer in [('S approve?','yes'),('S approve?\n  question detail','yes\n  verbatim detail')]:
            result=subprocess.run(['bash',str(area/'sup'/'owner-record.sh'),'S',question,answer],capture_output=True,text=True,env=dict(os.environ,**self.env))
            self.assertEqual(result.returncode,0,result.stderr)
            checked=self.command('verify');self.assertEqual(checked.returncode,0,checked.stderr)
        rows=CHAIN.decode(Path(self.env['OWNER_CHAIN']).read_text())
        self.assertEqual(len(rows),16)
        self.assertIn('question detail',json.loads(rows[-1][4]))
    def test_G026_checkpoint_rejects_paired_rollback_and_accepts_extension(self):
        self.echo(CHAIN.SEED_HEAD)
        ledger=Path(self.env['LEDGER']);chain=Path(self.env['OWNER_CHAIN'])
        old=(ledger.read_bytes(),chain.read_bytes())
        head=self.extend('- 2026-11-12T00:00:00Z OWNER chat S Question: «S approve?» Answer verbatim: «no»')
        self.echo(head)
        self.extend('- 2026-11-12T00:00:01Z OWNER chat T Question: «T approve?» Answer verbatim: «yes»')
        self.assertEqual(self.command('verify','--checkpoint',str(self.checkpoint)).returncode,0)
        ledger.write_bytes(old[0]);chain.write_bytes(old[1])
        self.assertNotEqual(self.command('verify','--checkpoint',str(self.checkpoint)).returncode,0)
        owner=Owner({},ledger.read_text,chain.read_text,expected_head=head)
        with self.assertRaises(ValueError):owner.blocks()
    def test_G026_shell_authorization_uses_latest_checkpoint(self):
        head='a'*40;diff='b'*64;ts='2026-11-12T00:00:00Z'
        yes=f'- {ts} OWNER chat GITHUB-APPROVAL pr=#7 head={head} diff={diff} Question: «Approve .github change #7 head={head[:12]} diff={diff[:12]}?» Answer verbatim: «yes»'
        self.echo(self.extend(yes));ledger=Path(self.env['LEDGER']);chain=Path(self.env['OWNER_CHAIN'])
        def check():return subprocess.run(['bash',str(SUP/'ledger-approval-check.sh'),'7',head,diff,ts],capture_output=True,text=True,env=dict(os.environ,**self.env))
        self.assertEqual(check().returncode,0,check().stderr)
        # Legitimate append proof keeps existing exact approval usable, even
        # before the next supervisor echo acknowledgement.
        self.extend('- 2026-11-12T00:00:01Z OWNER chat T Question: «T approve?» Answer verbatim: «yes»')
        self.assertEqual(check().returncode,0,check().stderr)
        owner=Owner({},ledger.read_text,chain.read_text)
        with patch.dict(os.environ,self.env):
            self.assertTrue(owner.exact('GITHUB-APPROVAL',7,head,diff,'ledger:'+ts))
        snapshot=(ledger.read_bytes(),chain.read_bytes())
        self.echo(self.extend(yes.replace(ts,'2026-11-12T00:00:02Z').replace('«yes»','«no»')))
        self.assertNotEqual(check().returncode,0)
        ledger.write_bytes(snapshot[0]);chain.write_bytes(snapshot[1])
        self.assertNotEqual(check().returncode,0,'paired rollback revived old approval')
    def test_G026_checkpoint_requires_completed_echo_and_never_regresses(self):
        self.echo(CHAIN.SEED_HEAD)
        head=self.extend('- 2026-11-12T00:00:00Z OWNER chat S Question: «S approve?» Answer verbatim: «no»')
        self.echo(head);before=self.checkpoint.read_bytes()
        self.assertNotEqual(self.command('checkpoint','--expected-head',head).returncode,0)
        self.assertEqual(self.checkpoint.read_bytes(),before)
        self.assertNotEqual(self.command('checkpoint','--expected-head',CHAIN.SEED_HEAD,'--echo-reference','chat:old').returncode,0)
        self.assertEqual(self.checkpoint.read_bytes(),before)
    def test_G026_missing_checkpoint_refuses_authorization(self):
        self.checkpoint.unlink()
        with patch.dict(os.environ,self.env):
            owner=Owner({},Path(self.env['LEDGER']).read_text,Path(self.env['OWNER_CHAIN']).read_text)
            with self.assertRaises((OSError,ValueError)):owner.blocks()
    def test_G026_checkpoint_capture_replays_without_live_filesystem(self):
        raw=self.checkpoint.read_bytes();self.checkpoint.unlink()
        self.checkpoint.symlink_to(self.root/'missing-original')
        with self.assertRaises(ValueError):CHAIN.checkpoint_head(self.checkpoint)
        self.assertEqual(CHAIN.checkpoint_head(self.checkpoint,lambda path:raw),CHAIN.SEED_HEAD)
    def delivery(self):
        state=self.root/'state';state.mkdir();q=Requests(state,100)
        with q.transaction():q.save(dict(active=dict(kind='MERGE-APPROVAL',pr=7,head='a'*40,requested=100,attempt=1),retired=[],ruleset_next=None))
        with patch('owner_requests.time.time',return_value=100),patch('owner_requests.subprocess.run',return_value=subprocess.CompletedProcess([],0)):
            publish_question(self.root/'outbox','Question','ownerask-7',['systemd-run','bash','wake-supervisor.sh'],state=state)
        return q
    def receipt(self,q,status,attempt=None):
        d=q.load()['active']['delivery'];r=d['inflight']
        Path(r['receipt']).write_text(json.dumps(dict(attempt=r['attempt'] if attempt is None else attempt,
            key=d['key'],message_sha256=hashlib.sha256(d['block'].encode()).hexdigest(),status=status,completed_at=q.now)))
    def test_G025_schedule_success_is_pending_until_terminal_receipt(self):
        q=self.delivery();d=q.load()['active']['delivery']
        self.assertFalse(d['woken'],'schedule success is not actual delivery')
        self.receipt(q,'success');q.now=101
        with patch('owner_requests.subprocess.run') as dispatch:
            self.assertEqual(_deliver(q,revalidate=False),0);dispatch.assert_not_called()
        self.assertTrue(q.load()['active']['delivery']['woken'])
    def test_G025_failure_receipt_retries_with_new_attempt_and_no_duplicate_outbox(self):
        q=self.delivery();self.receipt(q,'failure');q.now=101
        self.assertEqual(_deliver(q,revalidate=False),1)
        first=q.load()['active']['delivery'];self.assertFalse(first['woken'])
        q.now=first['next_retry']
        with patch('owner_requests.subprocess.run',return_value=subprocess.CompletedProcess([],0)):
            _deliver(q,revalidate=False)
        second=q.load()['active']['delivery'];self.assertNotEqual(first['last_attempt'],second['inflight']['attempt'])
        self.assertEqual((self.root/'outbox').read_text().count('Question'),1)
    def test_G025_wrong_attempt_or_missing_receipt_never_delivers(self):
        q=self.delivery();self.receipt(q,'success',attempt='wrong');q.now=101
        self.assertEqual(_deliver(q,revalidate=False),1)
        self.assertFalse(q.load()['active']['delivery']['woken'])
        self.assertTrue((q.root/'enforcement-question-alert.json').exists())
    def test_G025_missing_receipt_has_bounded_uncertain_retry(self):
        q=self.delivery();q.now=131
        with patch('owner_requests.subprocess.run') as dispatch:
            self.assertEqual(_deliver(q,revalidate=False),1);dispatch.assert_not_called()
        d=q.load()['active']['delivery'];self.assertFalse(d['woken']);self.assertGreater(d['next_retry'],q.now)
    def test_G025_legacy_scheduler_ack_is_migrated_to_real_delivery(self):
        q=self.delivery();data=q.load();d=data['active']['delivery'];d.pop('inflight');d['woken']=True;q.save(data)
        with patch('owner_requests.subprocess.run',return_value=subprocess.CompletedProcess([],0)) as dispatch:
            self.assertEqual(_deliver(q,revalidate=False),0);dispatch.assert_called_once()
        self.assertFalse(q.load()['active']['delivery']['woken'])
        self.assertTrue((q.root/'enforcement-question-alert.json').exists())
    def test_G025_real_wake_terminal_receipts_and_failure(self):
        area=self.root/'wakepilot';(area/'sup').mkdir(parents=True);state=area/'baloot-state';state.mkdir()
        (state/'supervisor-session').write_text('private-test-session')
        script=(SUP/'wake-supervisor.sh').read_text().replace('export PATH=/home/khalid/.npm-global/bin:/usr/local/bin:/usr/bin:/bin','export PATH="$TEST_BIN:/usr/bin:/bin"')
        target=area/'sup'/'wake-supervisor.sh';target.write_text(script)
        bin_=area/'bin';bin_.mkdir();claude=bin_/'claude'
        for status,rc in [('failure',1),('success',0)]:
            claude.write_text(f'#!/bin/sh\nexit {rc}\n');claude.chmod(0o755)
            receipt=state/(status+'.json')
            result=subprocess.run(['bash',str(target),'key','Question','--receipt',str(receipt),'--attempt',status],capture_output=True,text=True,env=dict(os.environ,TEST_BIN=str(bin_)))
            self.assertEqual(result.returncode,rc,result.stderr)
            self.assertTrue(receipt.exists(),'wake completion must persist a terminal receipt')
            data=json.loads(receipt.read_text());self.assertEqual(data['status'],status);self.assertEqual(data['attempt'],status)

if __name__=='__main__':unittest.main()
