"""Owner operation lifecycle persistence regressions."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from sup.tests import test_owner_telegram as fixture
from sup.tests import test_p0_45r_worker_ingress as worker_fixture
from sup.owner_telegram_parts.operation_state import derive_operation, effective_phase, failure_fields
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

    def test_failure_fields_rejects_unhashable_list_phases(self):
        for phase in ([], ['completion']):
            with self.subTest(phase=phase):
                with patch.object(self.bridge, 'load', return_value={
                        'questions': {'q1': {'phase': phase}}}):
                    self.assertEqual(failure_fields(self.bridge, ('questions', 'q1')),
                                     {'operation_section': 'questions',
                                      'operation_key': 'q1',
                                      'operation_phase': 'unknown'})

    def test_failure_fields_rejects_unhashable_dict_phases(self):
        for phase in ({}, {'phase': 'completion'}):
            with self.subTest(phase=phase):
                with patch.object(self.bridge, 'load', return_value={
                        'questions': {'q1': {'phase': phase}}}):
                    self.assertEqual(failure_fields(self.bridge, ('questions', 'q1')),
                                     {'operation_section': 'questions',
                                      'operation_key': 'q1',
                                      'operation_phase': 'unknown'})

    def test_failure_fields_rejects_malformed_keys(self):
        for key in ('questions', (), ('questions',), ['questions', 'q1'], ([], 'q1'),
                    ('not-an-operation', 'q1')):
            with self.subTest(key=key):
                self.assertEqual(failure_fields(self.bridge, key), {})

    def test_failure_fields_handles_malformed_state_layers(self):
        cases = (
            [],
            {'questions': []},
            {'questions': {'q1': []}},
        )
        for state in cases:
            with self.subTest(state=state):
                with patch.object(self.bridge, 'load', return_value=state):
                    self.assertEqual(failure_fields(self.bridge, ('questions', 'q1')),
                                     {'operation_section': 'questions',
                                      'operation_key': 'q1',
                                      'operation_phase': 'unknown'})

    def test_failure_fields_swallows_loader_oserror_and_valueerror(self):
        expected = {
            'operation_section': 'questions',
            'operation_key': 'q1',
            'operation_phase': 'unknown',
        }
        for error in (OSError('state unavailable'), ValueError('invalid state')):
            with self.subTest(error=type(error).__name__):
                with patch.object(self.bridge, 'load', side_effect=error):
                    self.assertEqual(failure_fields(self.bridge, ('questions', 'q1')),
                                     expected)

    def test_failure_fields_accepts_each_operation_section(self):
        sections = ('questions', 'continue_backfills', 'scope_backfills')
        for section in sections:
            with self.subTest(section=section):
                with patch.object(self.bridge, 'load', return_value={
                        section: {'row': {'phase': 'completion'}}}):
                    self.assertEqual(failure_fields(self.bridge, (section, 'row')),
                                     {'operation_section': section,
                                      'operation_key': 'row',
                                      'operation_phase': 'completion'})

    def test_failure_fields_accepts_each_nonterminal_known_phase(self):
        phases = ('delivery', 'recording', 'completion', 'notification')
        for phase in phases:
            with self.subTest(phase=phase):
                with patch.object(self.bridge, 'load', return_value={
                        'questions': {'q1': {'phase': phase}}}):
                    self.assertEqual(failure_fields(self.bridge, ('questions', 'q1')),
                                     {'operation_section': 'questions',
                                      'operation_key': 'q1',
                                      'operation_phase': phase})

    def test_phase_table_and_precedence(self):
        cases = [
            ('sending', {}, 'delivery', 'delivery-pending'),
            ('sent', {}, 'delivery', 'delivery-pending'),
            ('uncertain', {}, 'delivery', 'delivery-uncertain'),
            ('recording', {}, 'recording', 'operation-recovery'),
            ('worker-recording', {}, 'recording', 'operation-recovery'),
            ('answered', {'pending': True}, 'completion', 'operation-recovery'),
            ('answered', {'recovery': True}, 'completion', 'operation-recovery'),
            ('answered', {}, 'complete', 'operation-complete'),
            ('sent', {'notification': True}, 'notification', 'notification-pending'),
            ('sent', {'text_ack': True}, 'notification', 'notification-pending'),
            ('answered', {'result_notification': True}, 'notification', 'notification-pending'),
            ('answered', {'pending': True, 'notification': True}, 'notification', 'notification-pending'),
        ]
        for status, flags, phase, reason in cases:
            with self.subTest(status=status, flags=flags):
                row = {'id': 'row-id', 'status': status}
                fields = derive_operation(row, None, '2026-11-30T00:00:00Z', 0, self.flags(**flags))
                self.assertEqual(fields['phase'], phase)
                self.assertEqual(fields['reason_code'], reason)
                self.assertEqual(fields['operation_id'], 'row-id')
        idless = derive_operation({'status': 'sent'}, None, 'stamp', 0, self.flags())
        self.assertIsNone(idless['operation_id'])

    def test_unknown_question_row_survives_offset_snapshot_save(self):
        old = {'id': 'old', 'status': 'recorded', 'phase': 'historical', 'x': 2}
        data = {'offset': 0, 'questions': {'old': old}}
        self.bridge._owner_api.atomic(self.bridge.store, json.dumps(data).encode())
        data['offset'] = 4
        self.bridge.save(data)
        self.assertEqual(data['questions']['old'], old)
        self.assertEqual(self.bridge.load()['offset'], 4)

    def test_list_shaped_durable_state_does_not_block_snapshot_save(self):
        self.bridge._owner_api.atomic(self.bridge.store, b'[]')
        old = {'id': 'old', 'status': 'recorded', 'phase': 'historical'}
        data = {'offset': 4, 'questions': {'old': old}}
        self.bridge.save(data)
        self.assertEqual(self.bridge.load()['questions']['old'], old)
        self.assertEqual(self.bridge.load()['offset'], 4)

    def test_targeted_save_over_list_shaped_durable_state(self):
        self.bridge._owner_api.atomic(self.bridge.store, b'[]')
        row = {'id': 'x', 'status': 'sent'}
        self.bridge.operation.target = ('questions', 'x')
        self.addCleanup(setattr, self.bridge.operation, 'target', None)
        self.bridge.save({'offset': 0, 'questions': {'x': row}})
        saved = self.bridge.load()
        self.assertEqual(saved['questions']['x']['status'], 'sent')
        self.assertEqual(saved['questions']['x']['phase'], 'delivery')

    def test_callback_refusal_fixture_stays_unchanged(self):
        path = Path('sup/tests/test_owner_callback_refusal_reasons.py')
        self.assertTrue(path.is_file())
        self.assertIn('test_callback_refusal_reasons_are_audited_and_acknowledged', path.read_text())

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
        self.assertEqual(row['phase'], 'delivery')
        self.assertEqual(row['operation_id'], 'x')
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
        for row in ({'status': 'recorded'}, {'status': 'pending'}, {}):
            self.assertIsNone(derive_operation(row, None, 't', 0, self.flags()))
        old = {'id': 'pending', 'status': 'pending', 'phase': 'historical'}
        data = {'offset': 0, 'questions': {'pending': old}}
        self.bridge._owner_api.atomic(self.bridge.store, json.dumps(data).encode())
        data['offset'] = 3
        self.bridge.save(data)
        self.assertEqual(self.bridge.load()['questions']['pending'], old)
        self.assertEqual(self.bridge.load()['offset'], 3)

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
                phase, age = effective_phase(dict(row, phase='completion'), 10, self.flags())
                self.assertEqual(phase, 'completion')
                self.assertIsNone(age)
                phase, age = effective_phase(dict(row, phase='complete'), 101, self.flags())
                self.assertEqual(phase, 'complete')
                self.assertIsNone(age)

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
        phase, age = effective_phase(data['questions']['x'], 0, self.flags(notification=True))
        self.assertEqual(phase, 'notification')
        self.assertIsNone(age)

    def test_targeted_bad_derivation_refuses_only_selected_row(self):
        data = {'questions': {'bad': {'id': 'bad', 'status': 'recorded'},
                              'other': {'id': 'other', 'status': 'sent'}}}
        self.bridge._owner_api.atomic(self.bridge.store, json.dumps(data).encode())
        data['offset'] = 9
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

    def test_stale_statusless_worker_save_preserves_clarification_binding(self):
        binding = {'parent_id': 'parent'}
        durable = {'questions': {'child': {'clarification_parent': binding}}}
        self.bridge._owner_api.atomic(self.bridge.store, json.dumps(durable).encode())
        stale = {'questions': {'child': {}}}
        self.bridge.operation.target = ('questions', 'child')
        self.bridge.save(stale)
        self.assertEqual(self.bridge.load()['questions']['child']['clarification_parent'], binding)
        self.bridge.operation.target = None

    def test_bad_phase_is_targeted_refusal_but_untargeted_preservation(self):
        row = {'id': 'x', 'status': 'sent', 'phase': 'bad-phase'}
        data = {'questions': {'x': row}}
        self.bridge._owner_api.atomic(self.bridge.store, json.dumps(data).encode())
        self.bridge.save(data)
        self.assertEqual(self.bridge.load()['questions']['x']['phase'], 'bad-phase')
        self.bridge._owner_api.atomic(
            self.bridge.store,
            json.dumps({'questions': {'x': {'id': 'x', 'status': 'sent', 'phase': 'delivery'}}}).encode(),
        )
        self.bridge.operation.target = ('questions', 'x')
        with self.assertRaises(Exception) as caught:
            self.bridge.save(data)
        self.assertEqual(str(caught.exception), 'operation state unavailable')
        self.bridge.operation.target = None
        transitioned = {'questions': {'x': dict(row, status='answered')}}
        self.bridge.save(transitioned)
        saved = self.bridge.load()['questions']['x']
        self.assertEqual(saved['status'], 'answered')
        self.assertEqual(saved['phase'], 'complete')
        self.assertNotIn('last_transition_at', saved)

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
                raw_before = json.dumps(row, sort_keys=True).encode()
                self.bridge.operation.target = (section, 'k')
                self.bridge.save(data)
                self.assertEqual(row, {'payload': {'status': 'opaque'}})
                self.assertEqual(json.dumps(row, sort_keys=True).encode(), raw_before)
        self.bridge.operation.target = None

    def test_direct_ingress_stamps_each_atomic_status_write(self):
        payload, _ = worker_fixture.WorkerIngress._evidence_envelope()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            worker_fixture._owner_files(root)
            state_path = root / 'owner-telegram-state.json'
            state_path.write_text(json.dumps({'questions': {'qid': {
                'id': 'qid', 'key': 'K', 'question': 'Approve?', 'status': 'sent',
                'phase': 'delivery', 'last_transition_at': 'old-stamp'}}}))
            paths = (state_path, root / 'ledger', root / 'chain.tsv', root / 'plan.json')
            original = owner_record.atomic
            snapshots = []
            original_derive = ingress.derive_operation
            prior_aliases = []

            def capture(path, raw):
                if Path(path) == state_path:
                    snapshots.append(json.loads(raw)['questions']['qid'].copy())
                return original(path, raw)

            def capture_derive(row, prior, timestamp, now_epoch, flags):
                prior_aliases.append(prior is row)
                return original_derive(row, prior, timestamp, now_epoch, flags)

            with patch.object(ingress.time, 'strftime', side_effect=['stamp-1', 'stamp-2']), \
                    patch.object(ingress.time, 'time', side_effect=[10, 11]), \
                    patch.object(ingress, '_paths', return_value=paths), \
                    patch.object(ingress, '_evidence', return_value=('K', 'Approve?', 'yes')), \
                    patch.object(ingress, 'require_owner'), \
                    patch.object(owner_record, 'record', side_effect=worker_fixture._append_mock_worker_record), \
                    patch.object(ingress, 'derive_operation', side_effect=capture_derive), \
                    patch.object(owner_record, 'atomic', side_effect=capture):
                ingress.submit(json.dumps(payload).encode())
        self.assertEqual([row['status'] for row in snapshots],
                         ['worker-recording', 'answered'])
        self.assertEqual([row['phase'] for row in snapshots], ['recording', 'complete'])
        self.assertEqual([row['reason_code'] for row in snapshots],
                         ['operation-recovery', 'operation-complete'])
        self.assertEqual([row['last_transition_at'] for row in snapshots], ['stamp-1', 'stamp-2'])
        self.assertEqual(prior_aliases, [False, False])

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
        with patch.object(self.bridge, 'operation_pending', side_effect=[False, ValueError('predicate')]):
            self.bridge.ask('POST-SEND-KEY', 'accepted question')
        rows = self.bridge.load()['questions']
        row = next(value for value in rows.values() if value.get('key') == 'POST-SEND-KEY')
        self.assertEqual(row['status'], 'sent')
        self.assertEqual(row['phase'], 'delivery')
        self.assertNotIn('last_transition_at', row)

    def test_idle_queue_age_uses_ingress_transition_timestamp(self):
        stamp = '2026-11-30T10:00:00Z'
        row = {'id': 'x', 'status': 'answered', 'phase': 'complete', 'reason_code': 'operation-complete',
               'last_transition_at': stamp}
        phase, age = effective_phase(row, 0, self.flags())
        self.assertEqual(phase, 'complete')
        self.assertEqual(age, stamp)

    def test_effective_phase_rejects_noncanonical_timestamps(self):
        stamps = ('2026-11-30T10:00:00', '2026-11-30T10:00:00+00:00',
                  '2026-11-30T10:00:00.000Z', 'not-a-time')
        for stamp in stamps:
            with self.subTest(stamp=stamp):
                row = {'id': 'x', 'status': 'answered', 'phase': 'complete',
                       'last_transition_at': stamp}
                phase, age = effective_phase(row, 0, self.flags())
                self.assertEqual(phase, 'complete')
                self.assertIsNone(age)

    def test_ingress_invalid_prior_phase_uses_status_fallback(self):
        payload, _ = worker_fixture.WorkerIngress._evidence_envelope()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            worker_fixture._owner_files(root)
            state_path = root / 'owner-telegram-state.json'
            state_path.write_text(json.dumps({'questions': {'qid': {
                'id': 'qid', 'key': 'K', 'question': 'Approve?', 'status': 'sent',
                'phase': 'invalid', 'last_transition_at': 'stale-stamp'}}}))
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
        self.assertEqual(snapshots[0]['phase'], 'recording')
        self.assertNotIn('last_transition_at', snapshots[0])

    def test_direct_ingress_rollback_stamps_delivery(self):
        payload, _ = worker_fixture.WorkerIngress._evidence_envelope()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            worker_fixture._owner_files(root)
            state_path = root / 'owner-telegram-state.json'
            state_path.write_text(json.dumps({'questions': {'qid': {
                'id': 'qid', 'key': 'K', 'question': 'Approve?', 'status': 'sent',
                'phase': 'delivery', 'last_transition_at': 'old-stamp'}}}))
            paths = (state_path, root / 'ledger', root / 'chain.tsv', root / 'plan.json')
            original = owner_record.atomic
            snapshots = []

            def capture(path, raw):
                if Path(path) == state_path:
                    snapshots.append(json.loads(raw)['questions']['qid'].copy())
                return original(path, raw)

            with patch.object(ingress.time, 'strftime', side_effect=['stamp-1', 'stamp-2']), \
                    patch.object(ingress.time, 'time', side_effect=[10, 11]), \
                    patch.object(ingress, '_paths', return_value=paths), \
                    patch.object(ingress, '_evidence', return_value=('K', 'Approve?', 'yes')), \
                    patch.object(ingress, 'require_owner'), \
                    patch.object(owner_record, 'record', side_effect=ValueError('rollback')), \
                    patch.object(owner_record, 'atomic', side_effect=capture), \
                    self.assertRaisesRegex(ValueError, 'rollback'):
                ingress.submit(json.dumps(payload).encode())
        self.assertEqual([row['status'] for row in snapshots], ['worker-recording', 'sent'])
        self.assertEqual(snapshots[-1]['phase'], 'delivery')
        self.assertEqual(snapshots[-1]['reason_code'], 'delivery-pending')
        self.assertEqual(snapshots[-1]['last_transition_at'], 'stamp-2')

    def test_duplicate_worker_recording_preserves_phase_and_timestamp(self):
        payload, _ = worker_fixture.WorkerIngress._evidence_envelope()
        stamp = '2026-11-30T10:00:00Z'
        digest = hashlib.sha256(b'yes').hexdigest()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            worker_fixture._owner_files(root)
            state_path = root / 'owner-telegram-state.json'
            state_path.write_text(json.dumps({'questions': {'qid': {
                'id': 'qid', 'key': 'K', 'question': 'Approve?', 'status': 'worker-recording',
                'worker_answer_sha256': digest, 'phase': 'recording',
                'reason_code': 'operation-recovery', 'last_transition_at': stamp}}}))
            paths = (state_path, root / 'ledger', root / 'chain.tsv', root / 'plan.json')
            original = owner_record.atomic
            snapshots = []

            def capture(path, raw):
                if Path(path) == state_path:
                    snapshots.append(json.loads(raw)['questions']['qid'].copy())
                return original(path, raw)

            with patch.object(ingress.time, 'strftime', side_effect=['stamp-1', 'stamp-2']), \
                    patch.object(ingress.time, 'time', side_effect=[10, 11]), \
                    patch.object(ingress, '_paths', return_value=paths), \
                    patch.object(ingress, '_evidence', return_value=('K', 'Approve?', 'yes')), \
                    patch.object(ingress, 'require_owner'), \
                    patch.object(owner_record, 'record', side_effect=worker_fixture._append_mock_worker_record), \
                    patch.object(owner_record, 'atomic', side_effect=capture):
                ingress.submit(json.dumps(payload).encode())
        self.assertEqual(snapshots[0]['phase'], 'recording')
        self.assertEqual(snapshots[0]['reason_code'], 'operation-recovery')
        self.assertEqual(snapshots[0]['last_transition_at'], stamp)


if __name__ == '__main__':
    unittest.main()
