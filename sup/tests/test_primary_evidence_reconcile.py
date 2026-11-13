"""Offline health/prep retries: exact escalation, head and code generation."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SUP))
import health_invariants as health
import primary_evidence as evidence


class PrimaryEvidenceReconcile(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.state=self.root/'baloot-state';self.state.mkdir()
        self.ev=self.state/'evidence-1726.md'
        self.alert=self.state/'ESCALATE-1726'
        self.record=self.state/'primary-evidence-collection-1726.json'
        self.head='a'*40
        self.now=1794528000
        self.generation=self.enterContext(patch.object(evidence,'tooling_generation',return_value='1'*64))
        self.head_lookup=self.enterContext(patch.object(evidence,'current_head',return_value=self.head))
        self.release=self.enterContext(patch.object(evidence,'release_escalation'))

    def fail(self,reason='npm ci failed: ENOSPC'):
        evidence.collection(self.ev,1726,self.head,'begin')
        evidence.collection(self.ev,1726,self.head,'fail',reason)
        self.alert.write_text(evidence.escalation_text(1726,self.head,reason))
        evidence.collection(self.ev,1726,self.head,'published')

    def row(self):
        return json.loads(self.record.read_text())

    def reconcile(self):
        self.now+=1
        return evidence.reconcile(self.state,self.now)

    def test_tooling_failure_retries_once_per_new_generation_through_health(self):
        self.fail()
        self.assertEqual(self.row()['reason_class'],'tooling')
        self.assertEqual(self.row()['generation'],'1'*64)
        self.generation.return_value='2'*64
        health.plan_alerts(self.state,self.root/'missing-plan')
        self.assertFalse(self.alert.exists())
        handled=list(self.state.glob('ESCALATE-1726.handled-tooling-*'))
        self.assertEqual(len(handled),1)
        self.assertIn('npm ci failed: ENOSPC',handled[0].read_text())
        self.assertEqual(self.row()['retry_generations'],['2'*64])
        self.release.assert_called_once_with(1726)
        log=(self.root/'baloot-log.txt').read_text()
        self.assertIn('evidence='+str(self.record),log)
        self.assertIn('head='+self.head,log)
        self.assertIn('generation='+'2'*64,log)
        # The next prep begin consumes the health allowance. A second failure
        # remains escalated, including after a rollback to a previously tried gen.
        self.fail()
        self.reconcile()
        self.assertTrue(self.alert.exists())
        self.assertEqual(self.row()['retry_generations'],['2'*64])
        with self.assertRaises(ValueError):
            evidence.collection(self.ev,1726,self.head,'begin')
        self.assertEqual(len(list(self.state.glob('*.handled-*'))),1)

    def test_same_generation_kept(self):
        self.fail();before=self.record.read_bytes()
        self.assertEqual(self.reconcile(),{})
        self.assertTrue(self.alert.exists())
        self.assertEqual(self.record.read_bytes(),before)
        self.head_lookup.assert_not_called()
        self.release.assert_not_called()

    def test_later_generation_retries_once_and_rollback_cannot_reuse_allowance(self):
        self.fail();self.generation.return_value='2'*64
        self.reconcile();self.fail()
        self.generation.return_value='3'*64
        self.reconcile();self.fail()
        self.generation.return_value='2'*64
        self.reconcile()
        self.assertTrue(self.alert.exists())
        self.assertEqual(self.row()['retry_generations'],['2'*64,'3'*64])

    def test_new_escalation_during_head_lookup_stays_open(self):
        self.fail();self.generation.return_value='2'*64
        def changed(_):
            self.alert.write_text('1726 newer test failure\n')
            return self.head
        self.head_lookup.side_effect=changed
        self.assertIn('primary-evidence-escalation-proof',self.reconcile())
        self.assertEqual(self.alert.read_text(),'1726 newer test failure\n')
        self.release.assert_not_called()

    def test_pr_failure_and_unknown_never_retried(self):
        for reason in ('test assertion failed: expected 2 got 1','npm ci failed',
                       'Flutter generated outputs unavailable: test failed'):
            with self.subTest(reason=reason):
                self.record.unlink(missing_ok=True);self.alert.unlink(missing_ok=True)
                self.fail(reason);self.generation.return_value='2'*64
                self.reconcile()
                self.assertTrue(self.alert.exists())
                self.assertNotEqual(self.row()['reason_class'],'tooling')
        self.head_lookup.assert_not_called()

    def test_head_change_kept(self):
        self.fail();before=self.record.read_bytes()
        self.generation.return_value='2'*64;self.head_lookup.return_value='b'*40
        self.reconcile()
        self.assertTrue(self.alert.exists())
        self.assertEqual(self.record.read_bytes(),before)

    def test_newer_escalation_kept_even_if_same_text(self):
        self.fail();self.generation.return_value='2'*64
        before=self.alert.read_text()
        replacement=self.state/'replacement';replacement.write_text(before)
        replacement.replace(self.alert)
        self.reconcile()
        self.assertTrue(self.alert.exists())
        self.assertEqual(self.alert.read_text(),before)
        self.assertEqual(self.row()['status'],'failed')

    def test_other_escalation_reason_kept(self):
        self.fail();self.generation.return_value='2'*64
        self.alert.write_text('1726 nochange-owner\n')
        self.reconcile()
        self.assertEqual(self.alert.read_text(),'1726 nochange-owner\n')

    def test_head_lookup_failure_stays_open(self):
        self.fail();self.generation.return_value='2'*64
        self.head_lookup.side_effect=subprocess.TimeoutExpired('gh',10)
        self.assertIn('primary-evidence-escalation-proof',self.reconcile())
        self.assertTrue(self.alert.exists())
        self.assertEqual(self.row()['status'],'failed')

    def test_label_release_failure_keeps_alert_and_recovers_same_allowance(self):
        self.fail();self.generation.return_value='2'*64
        self.release.side_effect=subprocess.CalledProcessError(1,'gh')
        self.assertIn('primary-evidence-escalation-proof',self.reconcile())
        self.assertTrue(self.alert.exists())
        self.assertEqual(self.row()['retry_generations'],['2'*64])
        self.release.side_effect=None
        self.reconcile()
        self.assertFalse(self.alert.exists())
        self.assertEqual(self.row()['retry_generations'],['2'*64])

    def test_failed_rename_can_resume_without_second_allowance(self):
        self.fail();self.generation.return_value='2'*64
        with patch.object(Path,'rename',side_effect=OSError('rename refused')):
            self.assertIn('primary-evidence-escalation-proof',self.reconcile())
        self.assertTrue(self.alert.exists())
        self.assertEqual(self.row()['retry_generations'],['2'*64])
        with self.assertRaises(ValueError):
            evidence.collection(self.ev,1726,self.head,'begin')
        self.reconcile()
        self.assertFalse(self.alert.exists())
        self.assertEqual(self.row()['retry_generations'],['2'*64])

    def test_legacy_flutter_missing_helper_migrates_only_after_installation(self):
        reason='Flutter generated outputs unavailable'
        self.record.write_text(json.dumps(dict(head=self.head,epoch=0,status='failed',reason=reason)))
        self.alert.write_text(evidence.escalation_text(1726,self.head,reason))
        helper=self.root/'gate_flutter_outputs.py'
        with patch.object(evidence,'flutter_helper',return_value=helper):
            self.reconcile();self.assertTrue(self.alert.exists())
            helper.write_text('# installed helper\n')
            stamp=max(self.record.stat().st_mtime_ns,self.alert.stat().st_mtime_ns)+1_000_000
            os.utime(helper,ns=(stamp,stamp))
            self.reconcile()
        self.assertFalse(self.alert.exists())
        self.assertEqual(self.row()['reason_class'],'tooling')
        self.assertEqual(self.row()['migration']['sha256'],evidence.sha(helper.read_bytes()))
        self.assertEqual(self.row()['status'],'retry-ready')

    def test_flutter_failure_with_installed_helper_is_unknown(self):
        helper=self.root/'gate_flutter_outputs.py';helper.write_text('# already installed\n')
        with patch.object(evidence,'flutter_helper',return_value=helper):
            self.fail('Flutter generated outputs unavailable')
            self.generation.return_value='2'*64
            self.reconcile()
        self.assertTrue(self.alert.exists())
        self.assertEqual(self.row()['reason_class'],'unknown')

    def test_new_flutter_missing_tool_failure_records_class_and_generation(self):
        with patch.object(evidence,'flutter_helper',return_value=self.root/'absent-helper.py'):
            self.fail('Flutter generated outputs unavailable')
            self.assertEqual(self.row()['reason_class'],'tooling')
            self.assertEqual(self.row()['generation'],'1'*64)
            self.generation.return_value='2'*64
            self.reconcile()
        self.assertFalse(self.alert.exists())

    def test_legacy_helper_older_than_failure_cannot_migrate(self):
        helper=self.root/'helper.py';helper.write_text('# helper\n');os.utime(helper,(1,1))
        reason='Flutter generated outputs unavailable'
        self.record.write_text(json.dumps(dict(head=self.head,epoch=0,status='failed',reason=reason)))
        self.alert.write_text(evidence.escalation_text(1726,self.head,reason))
        with patch.object(evidence,'flutter_helper',return_value=helper):self.reconcile()
        self.assertTrue(self.alert.exists())
        self.assertNotIn('generation',self.row())

    def test_republishing_legacy_failure_preserves_original_install_order(self):
        # An independently acknowledged alert must not erase the older failure
        # timestamp when prep republishes its still-failed collection record.
        reason='Flutter generated outputs unavailable'
        self.record.write_text(json.dumps(dict(head=self.head,epoch=0,status='failed',reason=reason)))
        os.utime(self.record,(1,1))
        helper=self.root/'helper.py';helper.write_text('# newly installed\n');os.utime(helper,(2,2))
        self.alert.write_text(evidence.escalation_text(1726,self.head,reason))
        with patch.object(evidence,'flutter_helper',return_value=helper):
            self.assertFalse(evidence.collection(self.ev,1726,self.head,'fail',reason))
            evidence.collection(self.ev,1726,self.head,'published')
            self.assertEqual(self.row()['reason_class'],'tooling')
            self.reconcile()
        self.assertFalse(self.alert.exists())

    def test_source_generation_changes_when_missing_devtool_is_installed(self):
        pilot=self.root/'baloot-autopilot3';(pilot/'sup').mkdir(parents=True)
        (pilot/'sup/primary_evidence.py').write_text('# producer\n')
        devtools=self.root/'codex-tasks/devtools';devtools.mkdir(parents=True)
        with patch.dict(os.environ,PILOT_TEST_TOOLS_ROOT=str(devtools.parent)), \
             patch.object(evidence,'__file__',str(pilot/'sup/primary_evidence.py')), \
             patch('subprocess.run',return_value=subprocess.CompletedProcess([],0,'c'*40+'\n','')):
            first=PrimaryEvidenceReconcile.original_generation()
            helper=devtools/'gate_flutter_outputs.py';helper.write_text('# helper\n')
            second=PrimaryEvidenceReconcile.original_generation()
            self.assertNotEqual(first,second)
            os.utime(helper,(1,1))
            self.assertEqual(second,PrimaryEvidenceReconcile.original_generation())

    original_generation=staticmethod(evidence.tooling_generation)


if __name__=='__main__':unittest.main()
