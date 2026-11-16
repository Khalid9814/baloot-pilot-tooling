"""Hosted actual landed Task -> Completion -> Owner -> activation and replay."""
import unittest
from sup.tests import merge_rollout_probe_fixture as fixtures


class ActivationJourney(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.f=fixtures.Fixture();cls.addClassCleanup(cls.f.close)
        cls.f.initialize_shared()

    def setUp(self):
        self.f.reset()

    def test_current_owner_activation_reverifies_completion_and_known_replay_does_not_launch(self):
        result,_=self.f.invoke('activation')
        self.assertEqual(result['status'],'completed')
        self.assertEqual(result['probe_count'],2)

    def test_delayed_owner_uses_current_task_not_expired_task_or_historical_go(self):
        result,_=self.f.invoke('delayed-owner')
        self.assertEqual(result['status'],'completed')
        self.assertEqual(result['probe_count'],2)

    def test_expired_owner_declaration_never_starts_a_replacement_probe_or_activates(self):
        result,_=self.f.invoke('expired-proposal')
        self.assertEqual(result['status'],'completed')
        self.assertEqual(result['probe_count'],1)

    def test_current_owner_denial_after_full_completion_refuses_before_selection(self):
        result,_=self.f.invoke('activation-owner-race')
        self.assertTrue(result['activation_refused']);self.assertEqual(result['probe_count'],2)
        self.assertFalse((self.f.base.state/'merge-record-activated').exists())

    def test_current_head_drift_after_full_completion_refuses_before_selection(self):
        result,_=self.f.invoke('activation-head-race')
        self.assertTrue(result['activation_refused']);self.assertEqual(result['probe_count'],2)
        self.assertFalse((self.f.base.state/'merge-record-activated').exists())

    def test_owner_expiry_during_full_verification_cannot_publish_activation(self):
        result,_=self.f.invoke('activation-expiry-race')
        self.assertTrue(result['activation_refused']);self.assertEqual(result['probe_count'],2)
        self.assertFalse((self.f.base.state/'merge-record-activated').exists())

    def test_interrupted_activation_is_restrictive_then_retries_current_completion_once(self):
        result,_=self.f.invoke('interrupted-activation-pointer')
        self.assertTrue(result['interruption_held']);self.assertEqual(result['probe_count'],3)
        self.assertEqual((self.f.base.state/'enforce-merge-record').read_bytes(),b'enforce\n')

    def test_new_owner_staging_request_does_not_silently_downgrade_activation(self):
        result,_=self.f.invoke('stage-after-activation')
        self.assertEqual(result['probe_count'],2)
        self.assertEqual((self.f.base.state/'enforce-merge-record').read_bytes(),b'enforce\n')
