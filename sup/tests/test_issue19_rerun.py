"""Actual controlled_rerun with the retained public run(argv) fixture seam."""
import json
import unittest
from unittest.mock import patch
from sup.tests import test_polish3_b2_slot as original
import sys
from pathlib import Path as _Path
sys.path.insert(0,str(_Path(__file__).resolve().parents[1]))
from plan_evidence_parts import github_mutations as m


class RerunOutcomes(unittest.TestCase):
    setUp=original.Rerun.setUp
    invoke=original.Rerun.invoke
    def transport(self,argv):
        if argv[:3]==['gh','api','-X']:
            self.posts+=1
            if getattr(self,'accepted',False):self.attempt+=1
            return self.result
        return original.Rerun.transport(self,argv)

    def test_explicit_transient_refusal_retries_after_backoff_then_confirms(self):
        self.result=m.Outcome(m.REJECTED,'http-rate-limit',True,60)
        with patch.object(m.time,'time',return_value=100),self.assertRaises(ValueError):self.invoke()
        with patch.object(m.time,'time',return_value=120),self.assertRaises(ValueError):self.invoke()
        self.assertEqual(self.posts,1)
        self.result=m.Outcome(m.CONFIRMED,'server accepted');self.accepted=True
        with patch.object(m.time,'time',return_value=160):self.invoke()
        receipt=json.loads((self.root/f'timeout-rerun-{original.HEAD}').read_text())
        self.assertEqual(self.posts,2);self.assertEqual(receipt['runs'][0]['confirmed_attempt'],2)
        self.assertEqual(len(receipt['runs'][0]['mutation']['attempts']),2)

    def test_5xx_or_lost_response_delayed_visibility_never_resends(self):
        self.result=m.Outcome(m.UNCERTAIN,'server-error-after-send')
        with self.assertRaises(ValueError):self.invoke()
        with self.assertRaises(ValueError):self.invoke()
        self.assertEqual(self.posts,1)
        self.attempt=2;self.invoke();self.invoke()
        self.assertEqual(self.posts,1)
        self.assertTrue((self.root/f'timeout-rerun-{original.HEAD}').exists())

    def test_definite_rejection_cannot_own_another_actors_new_attempt(self):
        self.result=m.Outcome(m.REJECTED,'http-refusal-422')
        with self.assertRaises(ValueError):self.invoke()
        self.attempt=2
        with self.assertRaisesRegex(ValueError,'unowned'):self.invoke()
        self.assertEqual(self.posts,1);self.assertFalse((self.root/f'timeout-rerun-{original.HEAD}').exists())

    def test_crash_reservation_restarts_observe_only_and_escalates(self):
        self.result=m.Outcome(m.UNCERTAIN,'lost')
        with patch.object(m.time,'time',return_value=100),self.assertRaises(ValueError):self.invoke()
        with patch.object(m.time,'time',return_value=1001),self.assertRaisesRegex(ValueError,'supervisor'):self.invoke()
        journal=json.loads((self.root/f'timeout-rerun-intent-{original.HEAD}.json').read_text())
        self.assertTrue(journal['runs'][0]['mutation']['escalated']);self.assertEqual(self.posts,1)
        self.assertEqual(len(list(self.root.glob('ESCALATE-mutation-*.json'))),1)

    def test_new_active_run_blocks_retry_without_spending_another_attempt(self):
        self.result=m.Outcome(m.REJECTED,'http-rate-limit',True,60)
        with patch.object(m.time,'time',return_value=100),self.assertRaises(ValueError):self.invoke()
        self.busy=True
        with patch.object(m.time,'time',return_value=160),self.assertRaisesRegex(ValueError,'active replacement'):self.invoke()
        self.assertEqual(self.posts,1)

    def test_cached_receipt_is_bound_to_same_pr_head_and_runs(self):
        self.result=m.Outcome(m.CONFIRMED,'accepted');self.accepted=True;self.invoke()
        path=self.root/f'timeout-rerun-{original.HEAD}'
        receipt=json.loads(path.read_text());receipt['pr']=8;path.write_text(json.dumps(receipt))
        with self.assertRaisesRegex(ValueError,'receipt identity'):self.invoke()
        self.assertEqual(self.posts,1)

    def test_shadow_rerun_never_reserves_and_explicit_mock_optin_is_usable(self):
        import os
        self.result=m.Outcome(m.CONFIRMED,'accepted');self.accepted=True
        for value in (None,'1'):
            with self.subTest(value=value),patch.dict(os.environ):
                if value is None:os.environ.pop('BALOOT2_SHADOW',None)
                else:os.environ['BALOOT2_SHADOW']=value
                with patch.object(m.subprocess,'run') as execute,self.assertRaisesRegex(ValueError,'shadow mode'):self.invoke()
                execute.assert_not_called();self.assertEqual(self.posts,0)
                self.assertFalse((self.root/f'timeout-rerun-intent-{original.HEAD}.json').exists())
                self.assertFalse((self.root/'.rerun-mutation.lock').exists())
        self.invoke();self.assertEqual(self.posts,1)
        self.assertTrue((self.root/f'timeout-rerun-{original.HEAD}').exists())
