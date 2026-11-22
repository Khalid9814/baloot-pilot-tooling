"""Owner notifications run beyond reservation and request state locks."""
import fcntl
import hashlib
import json
import contextlib
import io
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

SUP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SUP))
from owner_requests import Requests,publish_question,deliver_questions,_deliver,_delivery_merge_lock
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

    def test_borrowed_merge_lock_remains_held_after_delivery_probe(self):
        path=self.root/'.baloot.lock'
        with path.open('a') as borrowed:
            fcntl.flock(borrowed,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with _delivery_merge_lock(self.q,borrowed):pass
            with path.open('a') as contender:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(contender,fcntl.LOCK_EX|fcntl.LOCK_NB)
            fcntl.flock(borrowed,fcntl.LOCK_UN)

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

    def test_watchdog_cannot_recover_reservation_during_publication(self):
        entered=threading.Event();continue_publish=threading.Event();delivery_done=threading.Event()
        failures=[];results=[]
        def publish(_):
            entered.set()
            if not continue_publish.wait(5):raise TimeoutError('publication interleave timed out')
            publish_question(self.root/'outbox','Question','interleave-7',['fixture-wake'],state=self.state)
        def reserve():
            try:self.q.reserve(self.r,'MERGE-APPROVAL',[self.r],publish=publish)
            except BaseException as exc:failures.append(exc)
        def watchdog():
            try:results.append(_deliver(self.q,revalidate=False))
            except BaseException as exc:failures.append(exc)
            finally:delivery_done.set()
        with patch('owner_requests.subprocess.run',side_effect=self.completed_wake):
            publisher=threading.Thread(target=reserve);publisher.start()
            self.assertTrue(entered.wait(2),'publisher did not reach the callback')
            worker=threading.Thread(target=watchdog);worker.start()
            try:
                self.assertTrue(delivery_done.wait(2),'watchdog did not leave while publication held the lock')
                self.assertEqual(results,[0],'watchdog should defer recovery when publication owns the merge lock')
                self.assertIsNotNone(self.q.load()['active'],'recovery cleared a live reservation')
            finally:
                continue_publish.set()
                publisher.join(5);worker.join(5)
        self.assertFalse(publisher.is_alive());self.assertFalse(worker.is_alive())
        self.assertEqual(failures,[])
        self.assertIsNotNone(self.q.load()['active'])
        self.assertIsInstance(self.q.load()['active'].get('delivery'),dict)

    def test_callback_without_durable_intent_does_not_deliver_or_clear_reservation(self):
        with patch('owner_requests.publish_question') as publication, patch('owner_requests.subprocess.run') as wake:
            self.q.reserve(self.r,'MERGE-APPROVAL',[self.r],publish=lambda request:publication(request))
        publication.assert_called_once();wake.assert_not_called()
        self.assertIsNotNone(self.q.load()['active'])

    def test_callback_failure_after_durable_intent_retains_loadable_request(self):
        def publish(_):
            publish_question(self.root/'outbox','Question','durable-7',['fixture-wake'],state=self.state)
            raise OSError('callback failed after publication')
        with self.assertRaises(OSError):
            with patch('owner_requests.subprocess.run',side_effect=OSError('wake unavailable')):
                self.q.reserve(self.r,'MERGE-APPROVAL',[self.r],publish=publish)
        active=self.q.load()['active']
        self.assertIsNotNone(active)
        self.assertIsInstance(active.get('delivery'),dict)
        self.assertEqual(active['delivery']['attempts'],0)

    def test_callback_oserror_without_intent_releases_reservation(self):
        with self.assertRaisesRegex(OSError,'callback failed'):
            self.q.reserve(self.r,'MERGE-APPROVAL',[self.r],publish=lambda _:(_ for _ in ()).throw(OSError('callback failed')))
        self.assertIsNone(self.q.load()['active'])

    def test_interleaved_guard_sees_pending_intent_and_cannot_put(self):
        seen=[]
        def publish(_):
            publish_question(self.root/'outbox','Question','guard-7',['fixture-wake'],state=self.state)
            active=self.q.load()['active']
            self.assertFalse(active['delivery']['woken'])
            seen.append('pending')
            with (self.root/'.baloot.lock').open('a') as lock:
                try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                except BlockingIOError:seen.append('guard-blocked')
                else:self.fail('interleaved guard acquired the PUT lock during publication')
                finally:fcntl.flock(lock,fcntl.LOCK_UN)
        with patch('owner_requests._deliver',return_value=1) as delivery:
            self.q.reserve(self.r,'MERGE-APPROVAL',[self.r],publish=publish)
        self.assertEqual(seen,['pending','guard-blocked'])
        delivery.assert_called_once()

    def test_scope_consumer_callback_without_intent_is_gated(self):
        # Mirrors test_scope_merge_slot_consumers: callback is present but mocked.
        self.assert_callback_without_intent_is_gated(publish=lambda request:None)

    def test_enforce_0e_publish_none_is_gated(self):
        self.assert_callback_without_intent_is_gated(publish=None)

    def test_enforce_fix1_publish_none_is_gated(self):
        self.assert_callback_without_intent_is_gated(publish=None)

    def assert_callback_without_intent_is_gated(self,publish):
        with patch('owner_requests._deliver') as delivery:
            self.q.reserve(self.r,'MERGE-APPROVAL',[self.r],publish=publish)
        delivery.assert_not_called()
        self.assertIsNotNone(self.q.load()['active'])

    def test_direct_publish_still_delivers_immediately_once(self):
        self.q._reserve(self.r,'MERGE-APPROVAL',[self.r])
        with patch('owner_requests.subprocess.run',side_effect=self.completed_wake) as wake:
            publish_question(self.root/'outbox','Question','direct-7',['fixture-wake'],state=self.state)
        wake.assert_called_once()
        self.assertTrue(self.q.load()['active']['delivery']['woken'])

    def test_expired_reservation_gets_new_bridge_identity_and_live_one_stays_sent(self):
        from owner_requests import TTL
        keys=[]
        def send(command,**kwargs):keys.append(command[1]);return self.completed_wake(command,**kwargs)
        with patch('owner_requests.subprocess.run',side_effect=send) as wake, patch('owner_requests.time.time',side_effect=lambda:self.q.now):
            self.q._reserve(self.r,'MERGE-APPROVAL',[self.r])
            publish_question(self.root/'outbox','Question','renew',['fixture-wake'],state=self.state)
            first=self.q.load()['active']['delivery']['key']
            from owner_requests import _deliver
            self.assertEqual(_deliver(self.q,revalidate=False),0)
            self.assertEqual(len(keys),1,'an unexpired delivered reservation must not resend')
            self.q.now+=TTL
            self.q._reserve(self.r,'MERGE-APPROVAL',[self.r])
            publish_question(self.root/'outbox','Question','renew',['fixture-wake'],state=self.state)
        self.assertEqual(wake.call_count,2)
        self.assertEqual(len(keys),2);self.assertNotEqual(first,self.q.load()['active']['delivery']['key'])
        self.assertEqual(keys[0],first);self.assertEqual(keys[1],self.q.load()['active']['delivery']['key'])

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

    def test_forged_success_receipts_never_wake_or_complete(self):
        from owner_delivery.defer import defer_delivery
        from owner_requests import _deliver
        for forged in ('message_sha256','attempt','well_formed_wrong_attempt','symlink'):
            with self.subTest(forged=forged),tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);state=root/'state';q=Requests(state,time.time())
                q._reserve(row(7,owner_merge=True),'MERGE-APPROVAL',[row(7,owner_merge=True)])
                with defer_delivery():publish_question(root/'outbox','Question','forged-7',['fixture-wake'],state=state)
                def forge(command,**kwargs):
                    receipt=Path(command[command.index('--receipt')+1]);attempt=command[command.index('--attempt')+1]
                    receipt.parent.mkdir(parents=True,exist_ok=True)
                    target=receipt.with_suffix('.target')
                    payload=dict(attempt=attempt,key=command[1],message_sha256=hashlib.sha256(command[2].encode()).hexdigest(),
                                 status='success',completed_at=q.now)
                    if forged=='message_sha256':payload['message_sha256']='0'*64
                    if forged=='attempt':payload['attempt']='bogus'
                    if forged=='well_formed_wrong_attempt':payload['attempt']='f'*32
                    target.write_text(json.dumps(payload))
                    if forged=='symlink':receipt.symlink_to(target)
                    else:receipt.write_text(json.dumps(payload))
                with patch('owner_requests.subprocess.run',side_effect=forge):
                    self.assertEqual(_deliver(q,revalidate=False),1)
                active=q.load()['active']
                self.assertIsNotNone(active)
                self.assertFalse(active['delivery']['woken'])
                self.assertNotIn('completion',active['delivery'])
                self.assertEqual(active['delivery']['attempts'],1)
                self.assertGreater(active['delivery']['next_retry'],q.now)

    def test_stored_receipt_with_wrong_well_formed_attempt_stays_pending(self):
        from owner_delivery.defer import defer_delivery
        from owner_requests import _deliver
        self.q._reserve(self.r,'MERGE-APPROVAL',[self.r])
        with defer_delivery():
            publish_question(self.root/'outbox','Question','stored-wrong-attempt-7',
                             ['fixture-wake'],state=self.state)
        attempt='a'*32;receipt=self.state/'owner-delivery-receipts'/(attempt+'.json')
        receipt.parent.mkdir(parents=True,exist_ok=True)
        with self.q.transaction():
            data=self.q.load();delivery=data['active']['delivery']
            delivery['inflight']=dict(attempt=attempt,receipt=str(receipt),deadline=self.q.now+30)
            delivery['next_retry']=0;self.q.save(data)
        receipt.write_text(json.dumps(dict(attempt='f'*32,key=delivery['key'],
            message_sha256=hashlib.sha256(delivery['block'].encode()).hexdigest(),
            status='success',completed_at=self.q.now)))

        with patch('owner_requests.subprocess.run') as wake:
            self.assertEqual(_deliver(self.q,revalidate=False),1)
        wake.assert_not_called()
        active=self.q.load()['active'];pending=active['delivery']
        self.assertFalse(pending['woken'])
        self.assertNotIn('completion',pending)
        self.assertEqual(pending['inflight']['attempt'],attempt)
        self.assertEqual(pending['attempts'],1)
        alert=json.loads((self.state/'enforcement-question-alert.json').read_text())
        self.assertEqual(alert['severity'],'WARN')
        self.assertIn('owner question delivery pending',alert['reason'])
        self.assertIn('invalid or mismatched terminal wake receipt',alert['reason'])

    def test_terminal_deadline_and_malformed_receipts_alert_crit_at_attempt_three(self):
        from owner_delivery.defer import defer_delivery
        cases=('terminal_same_call','terminal_receipt','deadline','malformed')
        for case in cases:
            with self.subTest(case=case),tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);state=root/'state';q=Requests(state,time.time())
                request=row(7,owner_merge=True);q._reserve(request,'MERGE-APPROVAL',[request])
                with defer_delivery():publish_question(root/'outbox','Question','alert-'+case,['fixture-wake'],state=state)
                attempt='a'*32;receipt=state/'owner-delivery-receipts'/(attempt+'.json')
                receipt.parent.mkdir(parents=True,exist_ok=True)
                with q.transaction():
                    data=q.load();delivery=data['active']['delivery'];delivery['attempts']=2
                    if case!='terminal_same_call':
                        delivery['inflight']=dict(attempt=attempt,receipt=str(receipt),deadline=q.now-1)
                    delivery['next_retry']=0;q.save(data)
                if case=='terminal_receipt':
                    receipt.write_text(json.dumps(dict(attempt=attempt,key=delivery['key'],
                        message_sha256=hashlib.sha256(delivery['block'].encode()).hexdigest(),
                        status='failure',completed_at=q.now)))
                elif case=='malformed':receipt.write_text('{')
                def terminal_failure(command,**kwargs):
                    command_receipt=Path(command[command.index('--receipt')+1])
                    command_attempt=command[command.index('--attempt')+1]
                    command_receipt.parent.mkdir(parents=True,exist_ok=True)
                    command_receipt.write_text(json.dumps(dict(attempt=command_attempt,key=command[1],
                        message_sha256=hashlib.sha256(command[2].encode()).hexdigest(),
                        status='failure',completed_at=q.now)))
                effect=terminal_failure if case=='terminal_same_call' else None
                with patch('owner_requests.subprocess.run',side_effect=effect) as wake:
                    self.assertEqual(_deliver(q,revalidate=False),1)
                if case=='terminal_same_call':wake.assert_called_once()
                else:wake.assert_not_called()
                alert=json.loads((state/'enforcement-question-alert.json').read_text())
                self.assertEqual(alert['severity'],'CRIT')
                self.assertIn('attempt 3:',alert['reason'])
                expected={'terminal_same_call':'terminal notification failure',
                    'terminal_receipt':'terminal notification failure',
                    'deadline':'notification completion unknown after deadline',
                    'malformed':'Expecting property name enclosed in double quotes'}[case]
                self.assertIn(expected,alert['reason'])

    def test_retry_failure_restores_legacy_alert_crit_and_stderr(self):
        from owner_delivery.defer import defer_delivery
        self.q._reserve(self.r,'MERGE-APPROVAL',[self.r])
        with defer_delivery():
            publish_question(self.root/'outbox','Question','alert-7',['fixture-wake'],state=self.state)
        with self.q.transaction():
            data=self.q.load();data['active']['delivery']['attempts']=2;self.q.save(data)
        stderr=io.StringIO()
        with contextlib.redirect_stderr(stderr),patch('owner_requests.subprocess.run',side_effect=OSError('offline')):
            self.assertEqual(_deliver(self.q,revalidate=False),1)
        alert=json.loads((self.state/'enforcement-question-alert.json').read_text())
        self.assertEqual(alert['severity'],'CRIT')
        self.assertIn('attempt 3',alert['reason'])
        self.assertIn('WARN owner question delivery pending',stderr.getvalue())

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
        with patch('owner_requests.time.time',return_value=self.q.now), \
             patch('owner_requests.subprocess.run',side_effect=replace_identity):
            from owner_requests import _deliver
            _deliver(self.q,revalidate=False)
        active=self.q.load()['active']
        self.assertEqual((active['requested'],active['head']),(self.q.now-1,'b'*40))
        self.assertNotIn('completion',active['delivery'])

    def test_concurrent_decision_retirement_discards_outcome_without_crit(self):
        from owner_delivery.defer import defer_delivery
        self.q._reserve(self.r,'MERGE-APPROVAL',[self.r])
        with defer_delivery():
            publish_question(self.root/'outbox','Question','retired-7',['fixture-wake'],state=self.state)
        original_now=self.q.now
        clock=[self.q.now]
        def retire_during_wake(command,**kwargs):
            self.probe_locks();clock[0]=self.q.now+1
            Requests(self.state,clock[0]).decision([row(7,head='b'*40,owner_merge=True)])
            receipt=Path(command[command.index('--receipt')+1]);attempt=command[command.index('--attempt')+1]
            receipt.write_text(json.dumps(dict(attempt=attempt,key=command[1],
                message_sha256=hashlib.sha256(command[2].encode()).hexdigest(),
                status='success',completed_at=clock[0])))
        with patch('owner_requests.time.time',side_effect=lambda:clock[0]), \
             patch('owner_requests.subprocess.run',side_effect=retire_during_wake):
            self.assertEqual(_deliver(self.q,revalidate=False),1)
        data=self.q.load()
        self.assertIsNone(data['active'])
        self.assertEqual(data['retired'][-1]['head'],'a'*40)
        self.assertGreater(data['retired'][-1]['ended'],original_now)
        self.assertNotIn('completion',data['retired'][-1]['delivery'])
        self.assertFalse((self.state/'enforcement-question-alert.json').exists())

    def test_malformed_state_during_wake_still_raises_crit(self):
        from owner_delivery.defer import defer_delivery
        self.q._reserve(self.r,'MERGE-APPROVAL',[self.r])
        with defer_delivery():
            publish_question(self.root/'outbox','Question','malformed-7',['fixture-wake'],state=self.state)
        def corrupt_during_wake(command,**kwargs):
            self.q.path.write_text('{')
            receipt=Path(command[command.index('--receipt')+1]);attempt=command[command.index('--attempt')+1]
            receipt.write_text(json.dumps(dict(attempt=attempt,key=command[1],
                message_sha256=hashlib.sha256(command[2].encode()).hexdigest(),
                status='success',completed_at=self.q.now)))
        with patch('owner_requests.subprocess.run',side_effect=corrupt_during_wake):
            self.assertEqual(_deliver(self.q,revalidate=False),1)
        alert=json.loads((self.state/'enforcement-question-alert.json').read_text())
        self.assertEqual(alert['severity'],'CRIT')
        self.assertIn('malformed owner request state',alert['reason'])


if __name__=='__main__':unittest.main()
