"""Owner notifications run beyond reservation and request state locks."""
import fcntl
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

SUP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SUP))
from owner_requests import Requests,publish_question,deliver_questions
from sup.tests.test_enforce_0d import row


class OwnerDeliveryBoundary(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.state=self.root/'state'
        self.q=Requests(self.state,time.time());self.r=row(7,owner_merge=True)

    def probe_locks(self):
        for path in (self.root/'.baloot.lock',self.state/'.owner-request.lock'):
            with path.open('a') as lock:
                try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                except BlockingIOError:self.fail(f'delivery subprocess owns {path.name}')
                finally:fcntl.flock(lock,fcntl.LOCK_UN)

    def completed_wake(self,command,**kwargs):
        self.probe_locks()
        active=self.q.load()['active']
        self.assertIsInstance(active.get('delivery'),dict,'durable delivery intent must precede notifier execution')
        self.assertIn(active['delivery']['block'],Path(active['delivery']['outbox']).read_text())
        receipt=Path(command[command.index('--receipt')+1])
        attempt=command[command.index('--attempt')+1]
        key=command[1];block=command[2]
        receipt.parent.mkdir(parents=True,exist_ok=True)
        receipt.write_text(json.dumps(dict(attempt=attempt,key=key,
            message_sha256=hashlib.sha256(block.encode()).hexdigest(),status='success',completed_at=self.q.now)))

    def test_reserve_persists_intent_then_delivers_after_merge_lock(self):
        seen=[]
        def publish(_):
            publish_question(self.root/'outbox','Question','ownerask-7',['fixture-wake'],state=self.state)
            seen.append('callback-returned')
        with patch('owner_requests.subprocess.run',side_effect=self.completed_wake) as wake:
            self.q.reserve(self.r,'MERGE-APPROVAL',[self.r],publish=publish)
        self.assertEqual(seen,['callback-returned'])
        wake.assert_called_once()
        self.assertTrue(self.q.load()['active']['delivery']['woken'])

    def test_callback_without_durable_intent_does_not_deliver_or_clear_reservation(self):
        with patch('owner_requests.publish_question') as publication, patch('owner_requests.subprocess.run') as wake:
            self.q.reserve(self.r,'MERGE-APPROVAL',[self.r],publish=lambda request:publication(request))
        publication.assert_called_once();wake.assert_not_called()
        self.assertIsNotNone(self.q.load()['active'])

    def test_direct_publish_still_delivers_immediately_once(self):
        self.q._reserve(self.r,'MERGE-APPROVAL',[self.r])
        with patch('owner_requests.subprocess.run',side_effect=self.completed_wake) as wake:
            publish_question(self.root/'outbox','Question','direct-7',['fixture-wake'],state=self.state)
        wake.assert_called_once()
        self.assertTrue(self.q.load()['active']['delivery']['woken'])

    def test_watchdog_runs_delivery_after_releasing_merge_and_request_locks(self):
        from owner_delivery.defer import defer_delivery
        self.q._reserve(self.r,'MERGE-APPROVAL',[self.r])
        with defer_delivery():
            publish_question(self.root/'outbox','Question','watchdog-7',['fixture-wake'],state=self.state)
        with patch('merge_slot.collect',return_value=[self.r]), \
             patch('merge_slot.ruleset_execution',return_value=None), \
             patch('owner_requests.subprocess.run',side_effect=self.completed_wake) as wake:
            self.assertEqual(deliver_questions(self.state,self.q.now),0)
        wake.assert_called_once()
        self.assertTrue(self.q.load()['active']['delivery']['woken'])

    def test_failed_delivery_keeps_active_request_retryable(self):
        self.q._reserve(self.r,'MERGE-APPROVAL',[self.r])
        from owner_delivery.defer import defer_delivery
        with defer_delivery():
            publish_question(self.root/'outbox','Question','failure-7',['fixture-wake'],state=self.state)
        with patch('merge_slot.collect',return_value=[self.r]), \
             patch('merge_slot.ruleset_execution',return_value=None), \
             patch('owner_requests.subprocess.run',side_effect=OSError('fixture unavailable')):
            self.assertEqual(deliver_questions(self.state,self.q.now),1)
        active=self.q.load()['active']
        self.assertIsNotNone(active)
        self.assertEqual(active['delivery']['attempts'],1)
        self.assertGreater(active['delivery']['next_retry'],self.q.now)

    def test_unreserved_publication_still_raises_on_wake_oserror(self):
        with patch('owner_requests.subprocess.run',side_effect=OSError('fixture unavailable')):
            with self.assertRaises(OSError):
                publish_question(self.root/'outbox','Question','legacy-7',['fixture-wake'])
        self.assertIn('Question',(self.root/'outbox').read_text())

    def test_stale_delivery_outcome_cannot_update_new_reservation(self):
        self.q._reserve(self.r,'MERGE-APPROVAL',[self.r])
        with patch('owner_requests.subprocess.run',side_effect=self.completed_wake):
            publish_question(self.root/'outbox','Question','stale-7',['fixture-wake'],state=self.state)
        self.q.now+=2
        def replace_identity(command,**kwargs):
            self.probe_locks()
            receipt=Path(command[command.index('--receipt')+1]);attempt=command[command.index('--attempt')+1]
            receipt.parent.mkdir(parents=True,exist_ok=True)
            receipt.write_text(json.dumps(dict(attempt=attempt,key=command[1],
                message_sha256=hashlib.sha256(b'Question').hexdigest(),status='success',completed_at=self.q.now)))
            with self.q.transaction():
                data=self.q.load();data['active']['requested']=self.q.now-1
                data['active']['head']='b'*40;self.q.save(data)
        # Publish once leaves an attempt-inflight receipt. Reset it so this call
        # owns the subprocess and the replacement occurs before its outcome write.
        with self.q.transaction():
            data=self.q.load();data['active']['delivery'].pop('completion',None)
            data['active']['delivery'].pop('last_attempt',None);data['active']['delivery']['woken']=False
            data['active']['delivery']['next_retry']=0;self.q.save(data)
        with patch('owner_requests.subprocess.run',side_effect=replace_identity):
            from owner_requests import _deliver
            _deliver(self.q,revalidate=False)
        active=self.q.load()['active']
        self.assertEqual((active['requested'],active['head']),(self.q.now-1,'b'*40))
        self.assertNotIn('completion',active['delivery'])


if __name__=='__main__':unittest.main()
