"""Owner request retries retain authority and validate live evidence."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SUP))
import owner_requests as o
from sup.tests.test_enforce_0d import row
from sup.tests.owner_delivery_fixture import success_receipt


class RequestLifecycle(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.state=Path(self.tmp.name)/'state';self.state.mkdir()
        self.q=o.Requests(self.state,1000);self.r=row(7,owner_merge=True)

    def test_F145_transient_same_head_is_requestable_with_new_attempt(self):
        self.q._reserve(self.r,'MERGE-APPROVAL',[self.r])
        self.q.decision([dict(self.r,green=False)])
        q=o.Requests(self.state,1001)
        active=q._reserve(self.r,'MERGE-APPROVAL',[self.r])
        self.assertEqual(active['attempt'],2)

    def test_F145_retirement_clears_asked_marker_but_answer_stays_terminal(self):
        r=row(7,github=True);self.q._reserve(r,'GITHUB-APPROVAL',[r])
        marker=self.state/'github-asked'/('7-'+r['head']);marker.parent.mkdir();marker.touch()
        self.q.decision([dict(r,review_pass=False)])
        self.assertFalse(marker.exists())
        q=o.Requests(self.state,1001);q._reserve(r,'GITHUB-APPROVAL',[r])
        q.decision([dict(r,approved=True)])
        with self.assertRaises(ValueError):q._reserve(r,'GITHUB-APPROVAL',[r])

    def test_F149_approved_draft_winner_precedes_new_owner_pause(self):
        winner=row(8,github=True,approved=True,green=False,no_red=True)
        with self.assertRaises(ValueError):self.q._reserve(self.r,'MERGE-APPROVAL',[self.r,winner])

    def test_F146_delivery_expiry_invalidates_ruleset_execution_explicitly(self):
        r=row(7,task_code='CI-READY-2-P1B3B');self.q._reserve(r,'OWN-RULESET-PRE',[r])
        with patch('merge_slot.collect',return_value=[r]),patch('merge_slot.ruleset_execution',return_value=None):
            self.assertEqual(o.deliver_questions(self.state,1000+o.TTL),0)
        q=o.Requests(self.state,1000+o.TTL);data=q.load();retired=data['retired'][-1]
        self.assertTrue(retired['invalidates_ruleset'])
        retired['reason']='translated prose must not control authority';q.save(data)
        self.assertIsNone(q.current_execution([r],dict(pr=7,head=r['head'],recorded_at=1001)))

    def retry_state(self, kind='MERGE-APPROVAL'):
        self.q._reserve(self.r,kind,[self.r])
        data=self.q.load();data['active']['delivery']=dict(outbox=str(self.state/'outbox'),block='stale question',
            key='k',wake=['wake'],marker=None,attempts=1,next_retry=1060,woken=False)
        self.q.save(data)

    def test_F148_changed_head_is_retired_before_retry_wake(self):
        self.retry_state()
        with patch('merge_slot.collect',return_value=[dict(self.r,head='b'*40)]),patch('owner_requests.subprocess.run') as wake:
            self.assertEqual(o.deliver_questions(self.state,1060),0);wake.assert_not_called()
        self.assertIsNone(o.Requests(self.state,1060).load()['active']);self.assertFalse((self.state/'outbox').exists())

    def test_F148_valid_retry_delivers_only_after_fresh_readiness(self):
        self.retry_state()
        with patch('merge_slot.collect',return_value=[self.r]) as collect,patch('owner_requests.subprocess.run',side_effect=success_receipt) as wake:
            self.assertEqual(o.deliver_questions(self.state,1060),0)
            collect.assert_called_once();wake.assert_called_once()
        self.assertTrue(o.Requests(self.state,1060).load()['active']['delivery']['woken'])

    def test_F148_changed_github_diff_retires_even_when_same_head_is_ready(self):
        self.r=row(7,github=True,diff='c'*64);self.retry_state('GITHUB-APPROVAL')
        with patch('merge_slot.collect',return_value=[dict(self.r,diff='d'*64)]),patch('owner_requests.subprocess.run') as wake:
            self.assertEqual(o.deliver_questions(self.state,1060),0);wake.assert_not_called()
        self.assertIsNone(o.Requests(self.state,1060).load()['active'])

    def test_F148_collection_failure_keeps_pending_with_visible_alert(self):
        self.retry_state()
        with patch('merge_slot.collect',side_effect=ValueError('API unavailable')),patch('owner_requests.subprocess.run') as wake:
            self.assertEqual(o.deliver_questions(self.state,1060),1);wake.assert_not_called()
        self.assertFalse(self.q.load()['active']['delivery']['woken'])
        self.assertIn('readiness', (self.state/'enforcement-question-alert.json').read_text())

    def test_F159_partial_delivery_is_recovered_and_alerted_without_hidden_crash(self):
        self.q._reserve(self.r,'MERGE-APPROVAL',[self.r]);data=self.q.load()
        data['active']['delivery']={'woken':False};self.q.save(data)
        original=self.q.path.read_bytes()
        self.assertEqual(o.deliver_questions(self.state,1060),1)
        self.assertIn('malformed', (self.state/'enforcement-question-alert.json').read_text())
        # G035: unknown publication keeps the pause for manual recovery.
        self.assertEqual(self.q.path.read_bytes(),original)
        self.assertIsNotNone(json.loads(original)['active'])
        with self.assertRaises(o.MalformedDelivery):self.q.load()
        backups=list(self.state.glob('owner-request.invalid-*'))
        self.assertEqual(len(backups),1)
        self.assertEqual(backups[0].read_bytes(),original)

    def test_F159_bad_retirement_schema_is_alerted_and_keeps_authority_state(self):
        self.q._reserve(self.r,'MERGE-APPROVAL',[self.r]);data=self.q.load()
        data['retired']=[dict(data['active'],reason='expired',ended='not a timestamp')];self.q.save(data)
        self.assertEqual(o.deliver_questions(self.state,1060),1)
        self.assertIn('malformed', (self.state/'enforcement-question-alert.json').read_text())
        self.assertEqual(json.loads(self.q.path.read_text())['active']['pr'],7)


if __name__=='__main__':unittest.main()
