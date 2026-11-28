"""Bound and validate retained owner request result receipts."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest

SUP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SUP))
from owner_requests import Requests,_deliver,publish_question
from sup.tests.test_enforce_0d import row


class OwnerRequestResultBounds(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.state=self.root/'state'
        self.q=Requests(self.state,time.time())
        self.request=row(7,owner_merge=True)
        self.q._reserve(self.request,'MERGE-APPROVAL',[self.request])
        from owner_delivery.defer import defer_delivery
        with defer_delivery():
            publish_question(self.root/'outbox','Question','receipt-7',['fixture-wake'],state=self.state)
        delivery=self.q.load()['active']['delivery']
        self.attempt='a'*32
        self.receipt=self.state/'owner-delivery-receipts'/(self.attempt+'.json')
        self.receipt.parent.mkdir(parents=True,exist_ok=True)
        with self.q.transaction():
            data=self.q.load()
            delivery=data['active']['delivery']
            delivery['inflight']=dict(attempt=self.attempt,receipt=str(self.receipt),deadline=self.q.now+30)
            delivery['next_retry']=0
            self.q.save(data)
        self.payload=dict(attempt=self.attempt,key=delivery['key'],
            message_sha256=hashlib.sha256(delivery['block'].encode()).hexdigest(),
            status='success',completed_at=self.q.now)

    def assert_refused(self,raw,expected,write=True):
        if write:
            self.receipt.write_bytes(raw)
        self.assertEqual(_deliver(self.q,revalidate=False),1)
        data=self.q.load()
        delivery=data['active']['delivery']
        self.assertFalse(delivery['woken'])
        self.assertNotIn('completion',delivery)
        self.assertEqual(delivery['attempts'],1)
        self.assertEqual(delivery['inflight']['attempt'],self.attempt)
        alert=json.loads((self.state/'enforcement-question-alert.json').read_text())
        self.assertEqual(alert['reason'],expected)

    def test_maximum_size_result_receipt_is_accepted(self):
        encoded=json.dumps(self.payload,separators=(',',':')).encode()
        self.receipt.write_bytes(encoded+b' '*(65536-len(encoded)))
        self.assertEqual(_deliver(self.q,revalidate=False),0)
        self.assertTrue(self.q.load()['active']['delivery']['woken'])

    def test_limit_plus_one_result_receipt_is_refused(self):
        encoded=json.dumps(self.payload,separators=(',',':')).encode()
        self.assert_refused(
            encoded+b' '*(65537-len(encoded)),
            'owner question delivery pending (%s), attempt 1: '
            'regular bounded repair record required: %s' % (
                self.q.load()['active']['delivery']['key'],
                self.receipt.name,
            ),
        )

    def test_oversized_result_receipt_cannot_complete_request(self):
        self.assert_refused(
            json.dumps(self.payload).encode()+b' '*65536,
            'owner question delivery pending (%s), attempt 1: '
            'regular bounded repair record required: %s' % (
                self.q.load()['active']['delivery']['key'],
                self.receipt.name,
            ),
        )

    def test_symlink_result_receipt_cannot_complete_request(self):
        target=self.receipt.with_suffix('.target')
        target.write_text(json.dumps(self.payload))
        self.receipt.symlink_to(target)
        key=self.q.load()['active']['delivery']['key']
        expected=(
            "owner question delivery pending (%s), attempt 1: "
            "[Errno 40] Too many levels of symbolic links: '%s'" % (
                key,
                self.receipt,
            )
        )
        self.assertEqual(_deliver(self.q,revalidate=False),1)
        self.assertFalse(self.q.load()['active']['delivery']['woken'])
        alert=json.loads((self.state/'enforcement-question-alert.json').read_text())
        self.assertEqual(alert['reason'],expected)

    def test_nonregular_result_receipt_cannot_complete_request(self):
        self.receipt.unlink(missing_ok=True)
        import os
        os.mkfifo(self.receipt)
        key=self.q.load()['active']['delivery']['key']
        self.assert_refused(
            b'',
            'owner question delivery pending (%s), attempt 1: '
            'regular bounded repair record required: %s' % (key,self.receipt.name),
            write=False,
        )

    def test_malformed_result_receipt_cannot_complete_request(self):
        key=self.q.load()['active']['delivery']['key']
        self.assert_refused(
            b'null',
            'owner question delivery pending (%s), attempt 1: '
            'invalid or mismatched terminal wake receipt' % key,
        )

    def test_scalar_root_result_receipt_cannot_complete_request(self):
        key=self.q.load()['active']['delivery']['key']
        self.assert_refused(
            b'1',
            'owner question delivery pending (%s), attempt 1: '
            'invalid or mismatched terminal wake receipt' % key,
        )

    def test_missing_completion_field_cannot_complete_request(self):
        key=self.q.load()['active']['delivery']['key']
        missing=dict(self.payload)
        del missing['completed_at']
        self.assert_refused(
            json.dumps(missing).encode(),
            'owner question delivery pending (%s), attempt 1: '
            'invalid or mismatched terminal wake receipt' % key,
        )

    def test_duplicate_keys_are_rejected(self):
        key=self.q.load()['active']['delivery']['key']
        self.assert_refused(
            b'{"x":1,"x":2}',
            'owner question delivery pending (%s), attempt 1: duplicate JSON key' % key,
        )

    def test_malformed_utf8_result_receipt_cannot_complete_request(self):
        key=self.q.load()['active']['delivery']['key']
        expected=(
            "owner question delivery pending (%s), attempt 1: "
            "'utf-8' codec can't decode byte 0xff in position 0: invalid start byte" % key
        )
        self.assert_refused(b'\xff',expected)

    def test_wrong_field_type_result_receipt_cannot_complete_request(self):
        key=self.q.load()['active']['delivery']['key']
        raw=json.dumps({**self.payload,'status':[]}).encode()
        self.assert_refused(
            raw,
            'owner question delivery pending (%s), attempt 1: '
            'invalid or mismatched terminal wake receipt' % key,
        )

    def test_wrong_attempt_receipt_cannot_complete_request(self):
        self.assert_refused(
            json.dumps({**self.payload,'attempt':'b'*32}).encode(),
            'owner question delivery pending (%s), attempt 1: '
            'invalid or mismatched terminal wake receipt' %
            self.q.load()['active']['delivery']['key'],
        )

    def test_failure_status_retries_without_waking_request(self):
        key=self.q.load()['active']['delivery']['key']
        self.receipt.write_text(json.dumps({**self.payload,'status':'failure'}))
        self.assertEqual(_deliver(self.q,revalidate=False),1)
        delivery=self.q.load()['active']['delivery']
        self.assertFalse(delivery['woken'])
        self.assertNotIn('completion',delivery)
        self.assertNotIn('inflight',delivery)
        self.assertEqual(delivery['attempts'],1)
        alert=json.loads((self.state/'enforcement-question-alert.json').read_text())
        self.assertEqual(
            alert['reason'],
            'owner question delivery pending (%s), attempt 1: '
            'terminal notification failure' % key,
        )

    def test_extra_receipt_fields_are_not_persisted(self):
        self.receipt.write_text(json.dumps({**self.payload,'extra':'discard'}))
        self.assertEqual(_deliver(self.q,revalidate=False),0)
        self.assertEqual(self.q.load()['active']['delivery']['completion'],self.payload)

    def test_missing_receipt_waits_for_inflight_deadline(self):
        self.assertEqual(_deliver(self.q,revalidate=False),0)
        delivery=self.q.load()['active']['delivery']
        self.assertFalse(delivery['woken'])
        self.assertEqual(delivery['inflight']['attempt'],self.attempt)


if __name__=='__main__':
    unittest.main()
