"""Owner operation lifecycle persistence regressions."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from sup.tests import test_owner_telegram as fixture
from sup.tests import test_p0_45r_worker_ingress as worker_fixture
from sup.owner_telegram_parts.operation_state import derive_operation, effective_phase
from sup.owner_worker import ingress
import owner_record


class OperationState(unittest.TestCase):
    def setUp(self):
        self.owner = fixture.Telegram()
        self.owner.setUp()
        self.addCleanup(self.owner.doCleanups)
        self.addCleanup(self.owner.tearDown)
        self.bridge = self.owner.bridge

    def flags(self, **values):
        return tuple(values.get(name, False) for name in
                     ('pending', 'notification', 'result_notification', 'text_ack', 'recovery'))

    def test_phase_table_and_precedence(self):
        cases = [
            ('sending', {}, 'delivery', 'delivery-pending'),
            ('sent', {}, 'delivery', 'delivery-pending'),
            ('uncertain', {}, 'delivery', 'delivery-uncertain'),
            ('recording', {}, 'recording', 'operation-recovery'),
            ('worker-recording', {}, 'recording', 'operation-recovery'),
            ('answered', {'pending': True}, 'completion', 'operation-recovery'),
            ('answered', {}, 'complete', 'operation-complete'),
            ('sent', {'notification': True}, 'notification', 'notification-pending'),
            ('answered', {'result_notification': True}, 'notification', 'notification-pending'),
        ]
        for status, flags, phase, reason in cases:
            with self.subTest(status=status, flags=flags):
                row = {'id': 'row-id', 'status': status}
                fields = derive_operation(row, None, '2026-11-30T00:00:00Z', 0, self.flags(**flags))
                self.assertEqual(fields['phase'], phase)
                self.assertEqual(fields['reason_code'], reason)
                self.assertEqual(fields['operation_id'], 'row-id')

    def test_unknown_question_row_survives_offset_snapshot_save(self):
        old = {'id': 'old', 'status': 'recorded', 'phase': 'historical', 'x': 2}
        data = {'offset': 0, 'questions': {'old': old}}
        self.bridge._owner_api.atomic(self.bridge.store, json.dumps(data).encode())
        data['offset'] = 4
        self.bridge.save(data)
        self.assertEqual(data['questions']['old'], old)
        self.assertEqual(self.bridge.load()['offset'], 4)

    def test_callback_refusal_fixture_stays_unchanged(self):
        self.assertTrue(Path('sup/tests/test_owner_callback_refusal_reasons.py').is_file())

    def test_untargeted_unknown_rows_do_not_block_managed_intake(self):
        old = {'id': 'old', 'status': 'recorded', 'phase': 'historical'}
        data = {'offset': 1, 'questions': {'old': old, 'new': {'id': 'new', 'status': 'sent'}}}
        self.bridge._owner_api.atomic(self.bridge.store, json.dumps(data).encode())
        data['questions']['new']['status'] = 'answered'
        data['offset'] = 2
        self.bridge.save(data)
        saved = self.bridge.load()
        self.assertEqual(saved['questions']['new']['phase'], 'complete')
        self.assertEqual(saved['offset'], 2)

    def test_untargeted_save_preserves_row_identity(self):
        row = {'id': 'x', 'status': 'sent'}
        data = {'questions': {'x': row}}
        self.bridge.save(data)
        row['later'] = True
        self.assertTrue(data['questions']['x']['later'])

    def test_timestamp_advances_on_status_or_phase_transition(self):
        prior = {'id': 'x', 'status': 'sent', 'phase': 'delivery', 'last_transition_at': 'old'}
        fields = derive_operation({'id': 'x', 'status': 'answered'}, prior,
                                  '2026-11-30T01:00:00Z', 0, self.flags())
        self.assertEqual(fields['last_transition_at'], '2026-11-30T01:00:00Z')

    def test_timestamp_is_preserved_on_noop_save(self):
        stamp = '2026-11-29T01:00:00Z'
        prior = {'id': 'x', 'status': 'sent', 'phase': 'delivery', 'last_transition_at': stamp}
        fields = derive_operation(prior, prior, 'new', 0, self.flags())
        self.assertEqual(fields['last_transition_at'], stamp)

    def test_targeted_legacy_backfill_has_no_age(self):
        row = {'id': 'x', 'status': 'sent'}
        fields = derive_operation(row, row, 'new', 0, self.flags())
        self.assertNotIn('last_transition_at', fields)

    def test_complete_rearm_keeps_notification_reason(self):
        fields = derive_operation({'id': 'x', 'status': 'answered'},
                                  {'id': 'x', 'status': 'answered', 'phase': 'complete'},
                                  'new', 0, self.flags(pending=True))
        self.assertEqual(fields['reason_code'], 'operation-rearmed')

    def test_unrecognized_snapshot_status_is_preserved(self):
        self.assertIsNone(derive_operation({'status': 'recorded'}, None, 't', 0, self.flags()))

    def test_effective_phase_disagreement_or_missing_metadata_has_unknown_age(self):
        row = {'id': 'x', 'status': 'sent', 'phase': 'complete',
               'last_transition_at': '2026-11-30T00:00:00Z'}
        phase, age = effective_phase(row, 0, self.flags())
        self.assertEqual(phase, 'delivery')
        self.assertIsNone(age)

    def test_future_retry_and_reconcile_deadlines_block_complete(self):
        for field in ('release_retry_after', 'release_reconcile_after'):
            with self.subTest(field=field):
                row = {'id': 'x', 'status': 'answered', field: 100}
                result = derive_operation(row, None, 't', 10, self.flags())
                self.assertEqual(result['phase'], 'completion')

    def test_successful_save_preserves_mode_and_key_order(self):
        data = {'questions': {'z': {'id': 'z', 'status': 'sent'},
                              'a': {'id': 'a', 'status': 'sent'}}}
        self.bridge.save(data)
        self.assertEqual(self.bridge.store.stat().st_mode & 0o777, 0o600)
        raw = self.bridge.store.read_text()
        self.assertLess(raw.index('"a"'), raw.index('"z"'))

    def test_untargeted_flag_only_change_does_not_rederive(self):
        row = {'id': 'x', 'status': 'sent', 'phase': 'delivery', 'last_transition_at': 'old'}
        self.bridge._owner_api.atomic(self.bridge.store,
                                      json.dumps({'questions': {'x': dict(row)}}).encode())
        data = {'questions': {'x': dict(row, notification_pending=True)}}
        self.bridge.save(data)
        self.assertEqual(data['questions']['x']['phase'], 'delivery')

    def test_targeted_bad_derivation_refuses_only_selected_row(self):
        data = {'questions': {'bad': {'id': 'bad', 'status': 'recorded'},
                              'other': {'id': 'other', 'status': 'sent'}}}
        self.bridge._owner_api.atomic(self.bridge.store, json.dumps(data).encode())
        before = self.bridge.store.read_bytes()
        mode = self.bridge.store.stat().st_mode & 0o777
        self.bridge.operation.target = ('questions', 'bad')
        with self.assertRaises(Exception) as caught:
            self.bridge.save(data)
        self.assertEqual(str(caught.exception), 'operation state unavailable')
        self.assertEqual(self.bridge.store.read_bytes(), before)
        self.assertEqual(self.bridge.store.stat().st_mode & 0o777, mode)
        self.assertFalse(list(self.bridge.state.glob('*.tmp')))
        self.bridge.operation.target = None

    def test_bad_phase_is_targeted_refusal_but_untargeted_preservation(self):
        row = {'id': 'x', 'status': 'sent', 'phase': 'bad-phase'}
        data = {'questions': {'x': row}}
        self.bridge._owner_api.atomic(self.bridge.store, json.dumps(data).encode())
        self.bridge.save(data)
        self.assertEqual(self.bridge.load()['questions']['x']['phase'], 'bad-phase')
        self.bridge.operation.target = ('questions', 'x')
        with self.assertRaises(Exception) as caught:
            self.bridge.save(data)
        self.assertEqual(str(caught.exception), 'operation state unavailable')
        self.bridge.operation.target = None

    def test_untargeted_symlink_store_refuses_before_write(self):
        target = self.owner.root / 'target.json'
        target.write_bytes(b'{"offset":0,"questions":{}}')
        self.bridge.store.unlink(missing_ok=True)
        self.bridge.store.symlink_to(target)
        before = target.read_bytes()
        with self.assertRaises(Exception):
            self.bridge.save({'offset': 1, 'questions': {}})
        self.assertEqual(target.read_bytes(), before)

    def test_complete_to_noncomplete_rearm_reason(self):
        result = derive_operation({'id': 'x', 'status': 'answered', 'notification_pending': True},
                                  {'id': 'x', 'status': 'answered', 'phase': 'complete'},
                                  'new', 0, self.flags(notification=True))
        self.assertEqual(result['reason_code'], 'notification-pending')

    def test_targeted_backfill_sections_save_unchanged(self):
        for section in ('continue_backfills', 'scope_backfills'):
            with self.subTest(section=section):
                row = {'payload': {'status': 'opaque'}}
                data = {section: {'k': row}}
                self.bridge.operation.target = (section, 'k')
                self.bridge.save(data)
                self.assertEqual(row, {'payload': {'status': 'opaque'}})
        self.bridge.operation.target = None

    def test_direct_ingress_stamps_each_atomic_status_write(self):
        payload, _ = worker_fixture.WorkerIngress._evidence_envelope()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            worker_fixture._owner_files(root)
            state_path = root / 'owner-telegram-state.json'
            state_path.write_text(json.dumps({'questions': {'qid': {
                'id': 'qid', 'key': 'K', 'question': 'Approve?', 'status': 'sent'}}}))
            paths = (state_path, root / 'ledger', root / 'chain.tsv', root / 'plan.json')
            original = owner_record.atomic
            snapshots = []

            def capture(path, raw):
                if Path(path) == state_path:
                    snapshots.append(json.loads(raw)['questions']['qid'].copy())
                return original(path, raw)

            with patch.object(ingress, '_paths', return_value=paths), \
                    patch.object(ingress, '_evidence', return_value=('K', 'Approve?', 'yes')), \
                    patch.object(ingress, 'require_owner'), \
                    patch.object(owner_record, 'record', side_effect=worker_fixture._append_mock_worker_record), \
                    patch.object(owner_record, 'atomic', side_effect=capture):
                ingress.submit(json.dumps(payload).encode())
        self.assertEqual([row['status'] for row in snapshots],
                         ['worker-recording', 'answered'])
        self.assertEqual([row['phase'] for row in snapshots], ['recording', 'complete'])
        self.assertTrue(all(row.get('last_transition_at') for row in snapshots))

    def test_targeted_custody_winner_is_the_only_derived_row(self):
        durable = {'questions': {'winner': {'id': 'w', 'status': 'sent'},
                                 'old': {'id': 'old', 'status': 'recorded', 'phase': 'legacy'}}}
        self.bridge._owner_api.atomic(self.bridge.store, json.dumps(durable).encode())
        incoming = {'id': 'w', 'status': 'answered'}
        data = {'questions': {'winner': incoming, 'old': {'id': 'old', 'status': 'recorded'}}}
        self.bridge.operation.target = ('questions', 'winner')
        self.bridge.save(data)
        saved = self.bridge.load()['questions']
        self.assertEqual(saved['winner']['phase'], 'complete')
        self.assertEqual(saved['old'], durable['questions']['old'])
        self.bridge.operation.target = None

    def test_recognized_status_predicate_error_does_not_block_post_send(self):
        self.bridge.operation.target = ('questions', 'sent')
        data = {'questions': {'sent': {'id': 'sent', 'status': 'sent'}}}
        with patch.object(self.bridge, 'operation_pending', side_effect=ValueError('predicate')):
            self.bridge.save(data)
        row = self.bridge.load()['questions']['sent']
        self.assertEqual(row['status'], 'sent')
        self.assertEqual(row['phase'], 'delivery')
        self.assertNotIn('last_transition_at', row)
        self.bridge.operation.target = None

    def test_idle_queue_age_uses_ingress_transition_timestamp(self):
        stamp = '2026-11-30T10:00:00Z'
        row = {'id': 'x', 'status': 'answered', 'phase': 'complete', 'reason_code': 'operation-complete',
               'last_transition_at': stamp}
        phase, age = effective_phase(row, 0, self.flags())
        self.assertEqual(phase, 'complete')
        self.assertEqual(age, stamp)

    def test_ingress_invalid_prior_phase_uses_status_fallback(self):
        row = {'id': 'x', 'status': 'worker-recording'}
        ingress._stamp_operation(row, {'id': 'x', 'status': 'sent', 'phase': 'invalid'})
        self.assertEqual(row['phase'], 'recording')
        self.assertNotIn('last_transition_at', row)

    def test_direct_ingress_rollback_stamps_delivery(self):
        payload, _ = worker_fixture.WorkerIngress._evidence_envelope()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            worker_fixture._owner_files(root)
            state_path = root / 'owner-telegram-state.json'
            state_path.write_text(json.dumps({'questions': {'qid': {
                'id': 'qid', 'key': 'K', 'question': 'Approve?', 'status': 'sent'}}}))
            paths = (state_path, root / 'ledger', root / 'chain.tsv', root / 'plan.json')
            original = owner_record.atomic
            snapshots = []

            def capture(path, raw):
                if Path(path) == state_path:
                    snapshots.append(json.loads(raw)['questions']['qid'].copy())
                return original(path, raw)

            with patch.object(ingress, '_paths', return_value=paths), \
                    patch.object(ingress, '_evidence', return_value=('K', 'Approve?', 'yes')), \
                    patch.object(ingress, 'require_owner'), \
                    patch.object(owner_record, 'record', side_effect=ValueError('rollback')), \
                    patch.object(owner_record, 'atomic', side_effect=capture), \
                    self.assertRaisesRegex(ValueError, 'rollback'):
                ingress.submit(json.dumps(payload).encode())
        self.assertEqual([row['status'] for row in snapshots], ['worker-recording', 'sent'])
        self.assertEqual(snapshots[-1]['phase'], 'delivery')
        self.assertTrue(snapshots[-1]['last_transition_at'])


if __name__ == '__main__':
    unittest.main()
