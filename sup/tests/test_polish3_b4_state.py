"""Private-state regression probes; no live pilot resources."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'sup'))
import owner_requests as requests
import health_invariants as health
from sup.tests.test_enforce_0d import row
from sup.tests.owner_delivery_fixture import completion


class Claims(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.env=dict(os.environ,BALOOT_STATE=str(self.root))
    def claim(self,*args):
        return subprocess.run(['bash',str(ROOT/'sup/claim.sh'),*map(str,args)],env=self.env,capture_output=True,text=True)
    def test_G022_failed_holder_write_rolls_back_and_normal_claim_succeeds(self):
        bins=self.root/'bin';bins.mkdir();tool=bins/'mkdir'
        tool.write_text('#!/bin/bash\n/bin/mkdir "$@" || exit $?\ncase "$1" in */claimlock-7) /bin/mkdir "$1/holder";; esac\n');tool.chmod(0o755)
        self.env['PATH']=str(bins)+':'+os.environ['PATH']
        r=self.claim('claim',7,'khalidWorks',os.getpid())
        self.assertNotEqual(r.returncode,0,r.stderr)
        self.assertFalse((self.root/'claimlock-7').exists())
        self.env['PATH']=os.environ['PATH']
        self.assertEqual(self.claim('claim',7,'khalidWorks',os.getpid()).returncode,0)
        self.assertEqual((self.root/'claimlock-7/holder').read_text().split(),['khalidWorks',str(os.getpid())])
    def test_G071_local_start_identity_rejects_reused_pid_but_preserves_live_holder(self):
        self.assertEqual(self.claim('claim',7,'khalidWorks',os.getpid()).returncode,0)
        identity=self.root/'claimlock-7/identity.json'
        self.assertTrue(identity.is_file(),'claim must capture original process identity')
        saved=identity.read_text()
        self.assertNotEqual(self.claim('claim',7,'khalidWorks',os.getpid()).returncode,0)
        data=json.loads(saved);data['created']-=100;identity.write_text(json.dumps(data))
        self.assertEqual(self.claim('claim',7,'khalidWorks',os.getpid()).returncode,0)
        self.assertEqual(json.loads(identity.read_text())['created'],json.loads(saved)['created'])
    def test_G022_lastclaim_write_failure_cannot_report_success(self):
        (self.root/'lastclaim-7.tmp').mkdir()
        self.assertNotEqual(self.claim('claim',7,'khalidWorks',os.getpid()).returncode,0)
        self.assertFalse((self.root/'claimlock-7').exists())
    def test_G022_concurrent_claims_report_exactly_one_acquisition(self):
        command=['bash',str(ROOT/'sup/claim.sh'),'claim','7','khalidWorks',str(os.getpid())]
        workers=[subprocess.Popen(command,env=self.env,stdout=subprocess.PIPE,stderr=subprocess.PIPE) for _ in range(2)]
        for worker in workers:worker.communicate(timeout=10)
        self.assertEqual(sorted(w.returncode for w in workers),[0,1])


class Requests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)/'state';self.root.mkdir()
        self.q=requests.Requests(self.root,1000);self.r=row(7,owner_merge=True)
        self.q._reserve(self.r,'MERGE-APPROVAL',[self.r])
    def test_G035_malformed_acknowledged_or_unknown_delivery_preserves_pause_and_bytes(self):
        for delivery in ({'woken':True},{'woken':False},{'attempts':'bad'}):
            data=dict(active=dict(kind='MERGE-APPROVAL',pr=7,head=self.r['head'],requested=1000,delivery=delivery),retired=[],ruleset_next=None)
            self.q.save(data);before=self.q.path.read_bytes()
            self.assertEqual(requests.deliver_questions(self.root,1060),1)
            self.assertEqual(self.q.path.read_bytes(),before)
            self.assertIn('malformed',(self.root/'enforcement-question-alert.json').read_text())
            self.assertTrue(list(self.root.glob('owner-request.invalid-*')))
            backups=len(list(self.root.glob('owner-request.invalid-*')))
            self.assertEqual(requests.deliver_questions(self.root,1060),1)
            self.assertEqual(len(list(self.root.glob('owner-request.invalid-*'))),backups)
            with self.assertRaises(ValueError):self.q.decision([self.r])
    def test_G036_dangling_and_existing_symlinks_rejected_at_both_entrypoints(self):
        saved=self.q.path.read_bytes();self.q.path.unlink();target=self.root/'target'
        for exists in (False,True):
            if exists:target.write_bytes(saved)
            self.q.path.symlink_to(target)
            with self.assertRaises(ValueError):self.q.decision([self.r])
            self.assertEqual(requests.deliver_questions(self.root,1060),1)
            self.assertTrue(self.q.path.is_symlink())
            if exists:self.assertEqual(target.read_bytes(),saved)
            self.q.path.unlink()
    def test_G035_valid_delivered_pause_remains_active(self):
        data=self.q.load();data['active']['delivery']=dict(outbox='out',block='question',key='k',wake=['true'],marker=None,attempts=1,next_retry=0,woken=True,completion=completion('k','question'))
        self.q.save(data)
        self.assertEqual(requests.deliver_questions(self.root,1060),0)
        self.assertEqual(self.q.decision([self.r])['pause'],'MERGE-APPROVAL')


class Health(unittest.TestCase):
    def test_G146_bad_record_preserves_staged_and_other_records(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/'enforce-merge-record').write_text('staged')
            for name in ('enforcement-lock-alert.json','enforcement-outside-merges.json'):(root/name).mkdir()
            (root/'enforcement-question-alert.json').write_text(json.dumps(dict(severity='WARN',reason='retry pending')))
            alerts=health.plan_alerts(root,root/'missing-plan')
            self.assertIn('enforcement-merge-record',alerts)
            self.assertEqual(alerts['enforcement-question-delivery'],('WARN','retry pending'))
            self.assertEqual(alerts['enforcement-blocked-locks'][0],'CRIT')
            self.assertEqual(alerts['enforcement-outside-merges'][0],'CRIT')
    def test_G146_whole_check_returns_completed_and_later_invariants(self):
        temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        with patch.object(health,'deps_alerts',return_value={'dep':('CRIT','missing')}),patch.object(health.subprocess,'run'),patch.object(health,'lessons_alerts',return_value={'lesson':('CRIT','bad')}),patch.object(health,'ledger_alerts',return_value={'ledger':('CRIT','bad')}),patch.object(health,'plan_alerts',side_effect=OSError('unreadable')),patch('agreement_producer.wait_alerts',return_value={'wait':('WARN','late')}),patch.object(health,'results_alerts',return_value={'results':('WARN','new')}),patch.object(health,'nochange_alerts',return_value={'nc':('WARN','stop')}):
            alerts=health.check(state=temporary.name)
            self.assertTrue({'lesson','ledger','wait','results','nc'}<=alerts.keys())
            self.assertEqual(alerts['enforcement-health'][0],'CRIT')

if __name__=='__main__':unittest.main()
