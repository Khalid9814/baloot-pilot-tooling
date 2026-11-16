"""Hosted exact incident identity, owner-question deduplication and credit bounds."""
import copy
import os
import subprocess
import unittest
from unittest.mock import patch
from sup.tests.repair_round_fixture import RoundFixture, load, save
from repair_lifecycle import checkpoints
from owner_continuation import ask_stopped


class Checkpoints(RoundFixture, unittest.TestCase):
    def test_repeated_stop_and_epoch_only_change_have_one_question_and_outcome(self):
        self.adopt(2)
        first=self.rpc('checkpoint',kind='nochange',inputs_sha256='a'*64)
        with patch('subprocess.run',return_value=subprocess.CompletedProcess([],0)) as deliver:
            ask_stopped(self.state,7)
            row=load(self.state,7);row['epoch']+=1;save(self.state/'pr-lifecycle-7.json',row)
            self.rpc('checkpoint',kind='nochange',inputs_sha256='a'*64)
            ask_stopped(self.state,7);ask_stopped(self.state,7)
        deliver.assert_called_once()
        self.assertEqual(load(self.state,7)['incident_sha256'],first['incident_sha256'])
        self.assertEqual(len(load(self.state,7)['checkpoints']),1)

    def test_different_policy_input_creates_new_question_and_retains_old_receipt(self):
        self.adopt(2)
        first=self.rpc('checkpoint',kind='policy',inputs_sha256='a'*64)
        old=copy.deepcopy(first['checkpoints'][0])
        with patch('subprocess.run',return_value=subprocess.CompletedProcess([],0)) as deliver:
            ask_stopped(self.state,7)
            second=self.rpc('checkpoint',kind='policy',inputs_sha256='b'*64)
            ask_stopped(self.state,7)
        self.assertEqual(deliver.call_count,2)
        self.assertNotEqual(first['incident_sha256'],second['incident_sha256'])
        self.assertEqual(second['checkpoints'][0],old)
        self.assertEqual(len(second['checkpoints']),2)

    def test_handled_rename_and_mtime_churn_do_not_revoke_same_identity(self):
        self.adopt(2);self.rpc('checkpoint',kind='nochange',inputs_sha256='a'*64)
        row=load(self.state,7);old=copy.deepcopy(row)
        path=self.state/'ESCALATE-7';os.utime(path,(2000000000,2000000000))
        self.assertEqual(checkpoints.check_current(self.state,7,row)['id'],row['incident_sha256'])
        path.rename(self.state/'ESCALATE-7.handled-telegram-1')
        self.assertEqual(checkpoints.check_current(self.state,7,row)['id'],row['incident_sha256'])
        self.assertEqual(row,old)

    def test_new_open_policy_content_is_not_a_harmless_retry(self):
        self.adopt(2);self.rpc('checkpoint',kind='nochange',inputs_sha256='a'*64)
        row=load(self.state,7)
        (self.state/'ESCALATE-7').write_text('7 SCOPE_UPDATE_REQUIRED forbidden.py\n')
        with self.assertRaisesRegex(ValueError,'new policy'):checkpoints.check_current(self.state,7,row)
        self.assertTrue(load(self.state,7)['stopped'])

    def test_credit_before_checkpoint_does_not_extend_subsequent_allowance(self):
        self.adopt(1);old=self.reserve();self.complete(old)
        self.rpc('checkpoint',kind='nochange',inputs_sha256='a'*64)
        row=load(self.state,7);checkpoint=checkpoints.selected(row)
        self.assertEqual(checkpoint['count'],2)
        row['stopped']=False;save(self.state/'pr-lifecycle-7.json',row)
        self.claim(pid=121);self.credit([old])
        row=load(self.state,7)
        self.assertEqual(checkpoints.question_checkpoint(self.state,7,row),2)
        self.assertEqual(checkpoints.continuation_ceiling(self.state,7,row,2,3)-self.charged(),3)
        self.assertEqual(checkpoints.selected(row),checkpoint)

    def test_credit_cannot_release_a_stopped_checkpoint(self):
        self.adopt();attempt=self.reserve();self.complete(attempt)
        self.rpc('checkpoint',kind='size',inputs_sha256='a'*64);self.claim(pid=121)
        before=(self.state/'pr-lifecycle-7.json').read_bytes()
        with self.assertRaisesRegex(ValueError,'cannot release'):self.credit([attempt])
        self.assertEqual((self.state/'pr-lifecycle-7.json').read_bytes(),before)

    def test_size_and_exhaustion_share_canonical_stopped_split_disposition(self):
        self.adopt(5)
        with self.assertRaisesRegex(ValueError,'exhausted'):self.reserve()
        first=load(self.state,7)
        self.assertEqual(checkpoints.selected(first)['disposition'],'split')
        self.assertTrue(first['stopped'])
        second=self.rpc('checkpoint',kind='size',inputs_sha256='e'*64)
        self.assertTrue(second['stopped'])
        self.assertEqual(checkpoints.selected(second)['disposition'],'split')
        self.assertNotEqual(first['incident_sha256'],second['incident_sha256'])

    def test_partial_projection_recovery_preserves_third_bytes(self):
        self.adopt(2)
        row=load(self.state,7)
        checkpoint=checkpoints.stop(self.state,7,row,'size','a'*64)
        save(self.state/'pr-lifecycle-7.json',row)
        (self.state/'ESCALATE-7').write_text('new unrelated policy incident\n')
        with self.assertRaisesRegex(ValueError,'outside checkpoint'):
            checkpoints.materialize(self.state,7,row)
        self.assertEqual((self.state/'ESCALATE-7').read_text(),'new unrelated policy incident\n')
        self.assertEqual(load(self.state,7)['incident_sha256'],checkpoint['id'])

    def test_missing_projection_can_be_recovered_without_new_incident(self):
        self.adopt(2);row=load(self.state,7)
        checkpoint=checkpoints.stop(self.state,7,row,'size','a'*64)
        save(self.state/'pr-lifecycle-7.json',row)
        checkpoints.materialize(self.state,7,row);checkpoints.materialize(self.state,7,row)
        self.assertEqual((self.state/'ESCALATE-7').read_text(),checkpoint['marker'])
        self.assertEqual(len(load(self.state,7)['checkpoints']),1)

    def test_watchdog_reads_canonical_split_even_when_counter_and_marker_projection_are_absent(self):
        self.adopt(5)
        with self.assertRaisesRegex(ValueError,'exhausted'):self.reserve()
        (self.state/'fixcount-7').unlink();(self.state/'ESCALATE-7').unlink()
        import collections,re
        from pathlib import Path
        from sup.watchdog_parts.cycling import cycling_detector
        context=dict(collections=collections,re=re,os=os,Path=Path,S=str(self.state),events=[],
                     mins=lambda value:0,sh=lambda command:'OPEN',alerts={},incidents={})
        cycling_detector(context)
        self.assertEqual(context['alerts']['cycling-7'][0],'CRIT')
        self.assertIn('SPLIT',context['alerts']['cycling-7'][1])
        self.assertEqual(context['incidents']['cycling-7']['round'],5)
        self.assertFalse((self.state/'fixcount-7').exists())
