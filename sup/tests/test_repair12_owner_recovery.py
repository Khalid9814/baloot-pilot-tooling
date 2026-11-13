"""Offline A3-10/11/13 recovery, scheduling, and concurrent intake regressions."""
import json
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from sup.tests import test_owner_telegram as fixture
import owner_record as recording
import owner_telegram as tg
from plan_owner import CHAIN


class Recovery(unittest.TestCase):
    def fixture(self):
        f = fixture.Telegram(); f.setUp(); self.addCleanup(f.doCleanups)
        return f

    def pending(self, f, *, after_chain=False):
        original = recording.atomic
        def crash(path, raw):
            if Path(path) == f.root/'chain.tsv':
                if after_chain: original(path, raw)
                raise OSError('injected chain interruption')
            return original(path, raw)
        with patch.object(recording, 'atomic', side_effect=crash):
            with self.assertRaises(OSError):
                recording.record(f.root/'ledger', f.root/'chain.tsv', f.root/'plan.json',
                                 'FIRST', 'Authorize first?', 'yes', 'TELEGRAM update_id=99 message_id=71')
        return f.root/'ledger.owner-record.pending.json'

    def record(self, f, key='NEXT'):
        return recording.record(f.root/'ledger', f.root/'chain.tsv', f.root/'plan.json',
                                key, 'Authorize next?', 'no')

    def verify(self, f):
        expected = CHAIN.inventory((f.root/'ledger').read_text(), json.loads((f.root/'plan.json').read_text()))
        CHAIN.verify((f.root/'chain.tsv').read_text(), expected)
        return expected

    def test_journal_recovers_after_benign_status_append_and_legacy_journal(self):
        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                f = self.fixture(); journal = self.pending(f)
                if legacy:
                    pending = json.loads(journal.read_text()); pending.pop('before_length')
                    journal.write_text(json.dumps(pending))
                with (f.root/'ledger').open('a') as stream:
                    stream.write('- 2026-11-13T10:00:00Z SUPERVISOR dependency repaired\n')
                self.record(f)
                self.assertEqual(len(self.verify(f)), 16)
                self.assertFalse(journal.exists())
                self.assertIn('SUPERVISOR dependency repaired', (f.root/'ledger').read_text())

    def test_intent_before_append_recovers_after_status_without_stale_line_receipt(self):
        f = self.fixture(); request = f.request(); original = recording.atomic
        def crash_after_intent(path, raw):
            original(path, raw)
            if Path(path).name == 'ledger.owner-record.pending.json':
                raise OSError('injected death before ledger append')
        with patch.object(recording, 'atomic', side_effect=crash_after_intent):
            with self.assertRaises(OSError): f.deliver(f.update(request))
        with (f.root/'ledger').open('a') as stream:
            stream.write('- 2026-11-13T10:00:00Z SUPERVISOR recovery status\n')
        f.bridge = f.make(); f.deliver(f.update(request))
        q = f.stored_question(request)
        lines = (f.root/'ledger').read_text().splitlines()
        self.assertEqual(lines[q['receipt']['line']-1], q['receipt']['block'])
        self.assertEqual(len(f.extra_blocks()), 1)
        self.assertEqual(len(self.verify(f)), 15)
        self.assertFalse((f.root/'ledger.owner-record.pending.json').exists())

    def test_status_interleaved_with_initial_intent_returns_actual_reserved_line(self):
        f = self.fixture(); original = recording.atomic; fired = []
        def interleave(path, raw):
            original(path, raw)
            if Path(path).name == 'ledger.owner-record.pending.json' and len(fired) < 2:
                fired.append(True)
                with (f.root/'ledger').open('a') as stream:
                    stream.write('- 2026-11-13T10:00:00Z SUPERVISOR concurrent status\n')
        with patch.object(recording, 'atomic', side_effect=interleave): receipt = self.record(f)
        lines = (f.root/'ledger').read_text().splitlines()
        self.assertEqual(lines[receipt['line']-1], receipt['block'])
        self.assertEqual(fired, [True, True])
        self.assertEqual(len(self.verify(f)), 15)

    def test_completed_journal_recovers_with_later_serialized_owner_record(self):
        f = self.fixture(); journal = self.pending(f, after_chain=True)
        raw = journal.read_bytes(); journal.unlink()
        self.record(f, 'LATER')  # completed normal append through the same protocol
        journal.write_bytes(raw)
        self.record(f, 'LAST')
        self.assertEqual(len(self.verify(f)), 17)
        self.assertFalse(journal.exists())

    def test_tamper_unrelated_unchained_owner_or_duplicate_update_never_absorbed(self):
        for defect in ('prefix', 'span', 'unchained', 'duplicate'):
            with self.subTest(defect=defect):
                f = self.fixture(); journal = self.pending(f)
                path = f.root/'ledger'; raw = path.read_text()
                if defect == 'prefix': raw = 'changed\n'+raw
                elif defect == 'span': raw = raw.replace('Authorize first?', 'Tampered first?')
                elif defect == 'unchained':
                    raw += '- 2026-11-13T10:00:00Z OWNER chat FOREIGN Question: «Other?» Answer verbatim: «yes»\n'
                else:
                    raw += '- 2026-11-13T10:00:00Z OWNER chat FOREIGN TELEGRAM update_id=99 message_id=72 Question: «Other?» Answer verbatim: «yes»\n'
                path.write_text(raw); chain = (f.root/'chain.tsv').read_bytes()
                with self.assertRaises(ValueError): self.record(f)
                self.assertEqual((f.root/'chain.tsv').read_bytes(), chain)
                self.assertEqual(path.read_text(), raw)
                self.assertTrue(journal.exists())

    def test_same_generation_recovers_at_deadline_and_code_churn_cannot_renew(self):
        f = self.fixture(); request = f.exhaust_continue()
        q = f.stored_question(request); deadline = q['release_retry_after']
        lifecycle = (f.state/'pr-lifecycle-1726.json').read_bytes()
        grant = next((f.state/'owner-grants').iterdir()).read_bytes()
        f.transport.updates = []
        f.generation.return_value = 'b'*64
        with patch.object(tg.time, 'time', return_value=deadline-1), patch.object(tg.Bridge, 'unhold') as release:
            f.bridge = f.make(); f.bridge.poll_once()
        release.assert_not_called()
        f.generation.return_value = 'a'*64
        with patch.object(tg.time, 'time', return_value=deadline), patch.object(tg.Bridge, 'unhold') as release:
            f.bridge = f.make(); f.bridge.poll_once(); f.bridge.poll_once()
        release.assert_called_once()
        self.assertEqual(f.stored_question(request)['application'], 'applied')
        self.assertEqual((f.state/'pr-lifecycle-1726.json').read_bytes(), lifecycle)
        self.assertEqual(next((f.state/'owner-grants').iterdir()).read_bytes(), grant)
        self.assertEqual(len(f.extra_blocks()), 1)

    def test_park_backoff_is_durable_capped_and_owner_notice_deduplicated(self):
        f = self.fixture(); request = f.exhaust_continue(); f.transport.updates = []
        for park in range(1, 9):
            q = f.stored_question(request); deadline = q['release_retry_after']
            with patch.object(tg.time, 'time', return_value=deadline), \
                    patch.object(tg.Bridge, 'unhold', side_effect=tg.ReleaseDeferred('transport unavailable')) as release:
                for _ in range(3): f.bridge = f.make(); f.bridge.poll_once()
            self.assertEqual(release.call_count, 3)
            q = f.stored_question(request)
            self.assertEqual(q['release_retry_after']-deadline, min(3600, 60*2**min(park, 6)))
        rows = [json.loads(line) for line in (f.state/'owner-telegram.audit.jsonl').read_text().splitlines()]
        self.assertEqual(sum(row['event'] == 'release-exhausted' for row in rows), 1)
        self.assertEqual(len(f.extra_blocks()), 1)

    def test_blocked_release_allows_new_question_and_independent_callback(self):
        f = self.fixture(); first = f.scope_request()
        entered = threading.Event(); resume = threading.Event()
        def unhold(*_):
            entered.set()
            if not resume.wait(15): raise AssertionError('test release barrier timed out')
        bridge = f.bridge
        with patch.object(tg.Bridge, 'unhold', side_effect=unhold):
            f.transport.updates = [f.update(first)]
            try:
                bridge.poll_once(wait=False)
                self.assertTrue(entered.wait(5))
                # No global lock or stale worker save may lose this new request.
                other = f.make(); f.question = 'Authorize independent action for PR #9?'
                second = other.ask('INDEPENDENT-9', f.question)
                f.transport.updates = [f.update(second, n=11)]
                other.poll_once()
                saved = other.load()
                self.assertEqual(saved['offset'], 12)
                self.assertEqual(saved['questions'][second['id']]['status'], 'answered')
                self.assertIn('cb11', saved['callback_acks'])
                self.assertEqual(saved['questions'][first['id']]['application'], 'releasing')
            finally:
                resume.set()
                if bridge.executor:
                    bridge.executor.shutdown(wait=True); bridge.executor = None
        saved = bridge.load()
        self.assertEqual(saved['offset'], 12)
        self.assertEqual(saved['questions'][second['id']]['status'], 'answered')
        self.assertEqual(saved['questions'][first['id']]['application'], 'applied')
        self.assertEqual(len(f.extra_blocks()), 2)

    def test_recording_receipt_gap_cannot_create_duplicate_continuation_backfill(self):
        f = self.fixture(); request = f.continuation_request()
        entered = threading.Event(); resume = threading.Event()
        original = tg.record
        def pause_after_record(*args, **kwargs):
            receipt = original(*args, **kwargs)
            entered.set()
            if not resume.wait(15): raise AssertionError('test recording barrier timed out')
            return receipt
        bridge = f.bridge
        with patch.object(tg, 'record', side_effect=pause_after_record), patch.object(tg.Bridge, 'unhold') as release:
            f.transport.updates = [f.update(request)]
            try:
                bridge.poll_once(wait=False)
                self.assertTrue(entered.wait(5))
                f.transport.updates = []
                other = f.make(); other.poll_once()
                self.assertEqual(other.load().get('continue_backfills', {}), {})
                self.assertEqual(other.load()['questions'][request['id']]['status'], 'recording')
            finally:
                resume.set()
                if bridge.executor:
                    bridge.executor.shutdown(wait=True); bridge.executor = None
        release.assert_called_once()
        self.assertEqual(f.stored_question(request)['application'], 'applied')
        self.assertEqual(len(f.extra_blocks()), 1)

    def test_obsolete_prepared_journal_retires_without_touching_new_epoch(self):
        import pr_lifecycle
        f = self.fixture(); request = f.defer_continue()
        path = f.state/'pr-lifecycle-1726.json'; row = json.loads(path.read_text())
        row['epoch'] += 1; row['stopped'] = True; path.write_text(json.dumps(row))
        before = path.read_bytes(), (f.state/'ESCALATE-1726').read_bytes()
        f.transport.updates = []
        with patch.object(tg.Bridge, 'unhold') as release: f.bridge.poll_once()
        release.assert_not_called()
        self.assertEqual(pr_lifecycle.release_record(f.state, 1726)['phase'], 'unrelated')
        self.assertEqual((path.read_bytes(), (f.state/'ESCALATE-1726').read_bytes()), before)
        self.assertEqual(f.stored_question(request)['application'], 'release-unrelated')

    def test_verified_journal_finishes_even_without_pending_outbox_flags(self):
        import pr_lifecycle
        f = self.fixture(); request = f.scope_request()
        with patch.object(tg.Bridge, 'unhold', side_effect=tg.ReleaseDeferred('busy')):
            f.deliver(f.update(request))
        journal = pr_lifecycle.release_record(f.state, 1726)
        journal['phase'] = 'verified'; pr_lifecycle.save_release(f.state, 1726, journal)
        data = f.bridge.load(); q = data['questions'][request['id']]
        q.update(application='applied', completion_pending=False, notification_pending=False)
        f.bridge.save(data); f.transport.updates = []
        with patch.object(tg.Bridge, 'unhold') as release: f.bridge.poll_once()
        release.assert_not_called()
        self.assertEqual(pr_lifecycle.release_record(f.state, 1726)['phase'], 'completed')
        self.assertFalse((f.state/'ESCALATE-1726').exists())
        self.assertTrue((f.state/journal['handled']).is_file())

    def test_long_poll_does_not_hold_question_delivery_lock(self):
        f = self.fixture(); entered = threading.Event(); resume = threading.Event()
        transport = f.transport.__call__
        def blocked(method, payload):
            if method == 'getUpdates':
                entered.set()
                if not resume.wait(10): raise AssertionError('test intake barrier timed out')
            return transport(method, payload)
        f.bridge.injected_transport = blocked
        errors = []
        def poll():
            try: f.bridge.poll_once()
            except BaseException as exc: errors.append(exc)
        thread = threading.Thread(target=poll); thread.start()
        try:
            self.assertTrue(entered.wait(5))
            q = f.make().ask('DURING-POLL', 'Authorize while waiting?')
            self.assertEqual(q['status'], 'sent')
        finally: resume.set(); thread.join(10)
        self.assertFalse(thread.is_alive()); self.assertEqual(errors, [])


if __name__ == '__main__': unittest.main()
