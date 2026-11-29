"""Delivered landing sync receipts stay fenced until one bounded snapshot matches."""
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from sup.tests import test_landing as fixture


class LandingSyncResultBounds(unittest.TestCase):
    identity = 'a' * 64

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.deployment = self.root / 'deployment'
        self.queue = self.root / 'queue'
        self.state = self.deployment / 'runtime/baloot-state'
        self.generation = self.deployment / 'generations' / self.identity
        self.state.mkdir(parents=True)
        self.queue.mkdir()
        self.generation.mkdir(parents=True)
        (self.generation / 'generation.json').write_text(json.dumps({'generation': self.identity}))
        self.required = self.deployment / 'sync-required.json'
        self.required.write_bytes(b'{"generation":"' + self.identity.encode() + b'"}\n')
        self.row = dict(version=1, status='ok', observed=time.time(), code_generation=self.identity,
                        state_revision='b' * 64)
        self.output = self.queue / ('ap3-land-' + self.identity + '.out')
        self.output.write_text('SYNC-RESULT: ' + json.dumps(self.row) + '\n')
        self.queue_record = self.deployment / 'sync-queue' / (self.identity + '.json')
        self.queue_record.parent.mkdir()

    def call(self, timeout=0.1):
        return fixture.land.wait_sync(self.deployment, self.identity, self.queue, timeout)

    def refusal(self, expected, receipt=None):
        before = self.required.read_bytes()
        queue_before = {p.name: p.read_bytes() for p in self.queue_record.parent.iterdir()}
        if receipt is not None:
            receipt()
        with self.assertRaises(ValueError) as caught:
            self.call(0.01)
        self.assertEqual(str(caught.exception), expected)
        self.assertEqual(self.required.read_bytes(), before)
        self.assertEqual({p.name: p.read_bytes() for p in self.queue_record.parent.iterdir()}, queue_before)

    def deliver(self, raw):
        (self.state / 'sync-result.json').write_bytes(raw)

    def test_valid_delivery_acknowledges_after_snapshot_matches(self):
        import repair_lifecycle.records as records
        import sync_result

        self.deliver(json.dumps(self.row).encode())
        with patch.object(records, 'read', wraps=records.read) as bounded_read:
            self.assertEqual(self.call(), self.row)
        self.assertEqual(bounded_read.call_count, 1)
        self.assertEqual(bounded_read.call_args.args[1], sync_result.MAX_SYNC_JSON_BYTES)
        self.assertFalse(self.required.exists())
        saved = json.loads(self.queue_record.read_text())
        self.assertEqual(saved['result'], self.row)
        self.assertEqual(saved['status'], 'ok')

    def test_timeout_keeps_sync_requirement(self):
        self.output.unlink()
        with self.assertRaises(ValueError) as caught:
            self.call()
        expected = 'CRIT queued ap3-sync timed out; pilot remains fenced: ' + str(self.output)
        self.assertEqual(str(caught.exception), expected)
        self.assertTrue(self.required.exists())
        self.assertEqual(list(self.queue_record.parent.iterdir()), [])

    def test_one_line_requirement_refuses_duplicate_results(self):
        self.output.write_text(self.output.read_text() + 'SYNC-RESULT: ' + json.dumps(self.row) + '\n')
        self.refusal('CRIT queued ap3-sync has missing/duplicate result: ' + str(self.output))

    def test_generation_mismatch_preserves_sync_requirement(self):
        self.row['code_generation'] = 'c' * 64
        self.output.write_text('SYNC-RESULT: ' + json.dumps(self.row) + '\n')
        self.deliver(json.dumps(self.row).encode())
        self.refusal('CRIT queued ap3-sync failed or mismatched: invalid receipt; ' + str(self.output))
        self.row['code_generation'] = self.identity
        delivered = dict(self.row, code_generation='c' * 64)
        self.output.write_text('SYNC-RESULT: ' + json.dumps(self.row) + '\n')
        self.deliver(json.dumps(delivered).encode())
        self.refusal('CRIT queued ap3-sync output differs from fenced runtime result')

    def test_different_delivered_receipt_preserves_sync_requirement(self):
        other = dict(self.row, state_revision='c' * 64)
        self.deliver(json.dumps(other).encode())
        self.refusal('CRIT queued ap3-sync output differs from fenced runtime result')

    def test_maximum_size_delivered_receipt_is_accepted(self):
        import sync_result

        limit = 1024
        encoded = json.dumps(self.row).encode()
        self.deliver(encoded + b' ' * (limit - len(encoded)))
        with patch.object(sync_result, 'MAX_SYNC_JSON_BYTES', limit):
            self.assertEqual((self.state / 'sync-result.json').stat().st_size, limit)
            self.assertEqual(self.call(), self.row)
        self.assertFalse(self.required.exists())
        self.assertEqual(json.loads(self.queue_record.read_text())['result'], self.row)

    def test_oversized_delivered_receipt_never_acknowledges(self):
        import sync_result

        expected = 'CRIT queued ap3-sync fenced runtime result unreadable: repair record exceeds byte limit'
        with patch.object(sync_result, 'MAX_SYNC_JSON_BYTES', 1024):
            self.refusal(expected, lambda: self.deliver(b' ' * 1025))

    def publish_large_receipt(self, count):
        import base64
        import hashlib
        import state_generation as generation
        import sync_result

        values = {f'guidance-large-receipt-{index:04d}-' + 'x' * 90 + '.md': b'content'
                  for index in range(count)}
        files = {name: dict(data=base64.b64encode(raw).decode(),
                            sha256=hashlib.sha256(raw).hexdigest())
                 for name, raw in values.items()}
        incoming = dict(version=1, files=files, revision=generation.revision(files))
        baseline = generation.snapshot(self.state)
        generation.install(self.state, incoming, baseline)
        producer_row = sync_result._publish_locked(self.state, 'ok', self.identity)
        raw = (self.state / 'sync-result.json').read_bytes()
        return sync_result, producer_row, raw

    def test_large_producer_receipt_is_accepted_and_acknowledged(self):
        import sync_result

        sync_result, producer_row, raw = self.publish_large_receipt(250)
        self.assertGreater(len(raw), 65536)
        self.assertLess(len(raw), sync_result.MAX_SYNC_JSON_BYTES)
        self.row = producer_row
        self.output.write_text('SYNC-RESULT: ' + json.dumps(producer_row) + '\n')
        self.assertEqual(self.call(), producer_row)
        self.assertFalse(self.required.exists())
        self.assertEqual(json.loads(self.queue_record.read_text())['result'], producer_row)

    def test_realistic_producer_receipt_is_accepted_and_acknowledged(self):
        import sync_result

        sync_result, producer_row, raw = self.publish_large_receipt(1600)
        self.assertGreater(len(raw), 600000)
        self.assertLess(len(raw), sync_result.MAX_SYNC_JSON_BYTES)
        self.row = producer_row
        self.output.write_text('SYNC-RESULT: ' + json.dumps(producer_row) + '\n')
        self.assertEqual(self.call(), producer_row)
        self.assertFalse(self.required.exists())
        self.assertEqual(json.loads(self.queue_record.read_text())['result'], producer_row)

    def test_producer_receipt_above_one_mibibyte_is_accepted_and_acknowledged(self):
        import sync_result

        sync_result, producer_row, raw = self.publish_large_receipt(3000)
        self.assertGreater(len(raw), 1048576)
        self.assertLess(len(raw), sync_result.MAX_SYNC_JSON_BYTES)
        self.row = producer_row
        self.output.write_text('SYNC-RESULT: ' + json.dumps(producer_row) + '\n')
        self.assertEqual(self.call(), producer_row)
        self.assertFalse(self.required.exists())
        self.assertEqual(json.loads(self.queue_record.read_text())['result'], producer_row)

    def test_symlinked_delivered_receipt_never_acknowledges(self):
        path = self.state / 'sync-result.json'
        expected = 'CRIT queued ap3-sync fenced runtime result unreadable: '
        expected += '[Errno 40] Too many levels of symbolic links: ' + repr(str(path))
        target = self.root / 'live-receipt.json'
        target.write_bytes(json.dumps(self.row).encode())
        path.symlink_to(target)
        self.refusal(expected)
        path.unlink()
        self.refusal(expected, lambda: path.symlink_to(self.root / 'elsewhere'))

    def test_fifo_delivered_receipt_never_acknowledges(self):
        path = self.state / 'sync-result.json'
        expected = 'CRIT queued ap3-sync fenced runtime result unreadable: '
        expected += 'regular bounded repair record required: sync-result.json'
        self.refusal(expected,
                     lambda: os.mkfifo(path))

    def test_malformed_delivered_receipt_never_acknowledges(self):
        error = json.JSONDecodeError('Expecting property name enclosed in double quotes', '{bad', 1)
        self.refusal('CRIT queued ap3-sync fenced runtime result unreadable: ' + str(error),
                     lambda: self.deliver(b'{bad'))

    def test_scalar_delivered_receipt_never_acknowledges(self):
        self.refusal('CRIT queued ap3-sync fenced runtime result unreadable: delivered result root must be an object',
                     lambda: self.deliver(b'[]'))

    def test_duplicate_delivered_fields_never_acknowledge(self):
        self.refusal('CRIT queued ap3-sync fenced runtime result unreadable: duplicate JSON key',
                     lambda: self.deliver(b'{"version":1,"version":1}'))

    def test_invalid_utf8_delivered_receipt_never_acknowledges(self):
        invalid = b'\xff'
        decode_error = UnicodeDecodeError('utf-8', invalid, 0, 1, 'invalid start byte')
        expected = 'CRIT queued ap3-sync fenced runtime result unreadable: ' + str(decode_error)
        self.refusal(expected, lambda: self.deliver(invalid))

    def test_missing_delivered_receipt_never_acknowledges(self):
        self.refusal('CRIT queued ap3-sync fenced runtime result missing: ' + str(self.state / 'sync-result.json'))

    def test_changed_receipt_snapshot_never_acknowledges(self):
        path = self.state / 'sync-result.json'
        self.deliver(json.dumps(self.row).encode())
        import repair_lifecycle.records as records
        original = records.os.read
        original_open = records.os.open
        changed = False

        def opening(name, flags, *args, **kwargs):
            if str(name) == str(path):
                flags |= os.O_RDWR
            return original_open(name, flags, *args, **kwargs)

        def changing_read(fd, size):
            nonlocal changed
            if not changed:
                changed = True
                before = os.fstat(fd).st_size
                os.pwrite(fd, b' ', before)
            return original(fd, size)

        with patch.object(records.os, 'open', side_effect=opening), patch.object(
                records.os, 'read', side_effect=changing_read):
            self.refusal('CRIT queued ap3-sync fenced runtime result unreadable: repair record changed during read')


if __name__ == '__main__':
    unittest.main()
