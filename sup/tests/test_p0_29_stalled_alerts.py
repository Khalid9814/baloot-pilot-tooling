"""Real publication coverage for persisted owner operation stall alerts."""
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import threading
import unittest

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from watchdog_parts.publication import publish


NOW = dt.datetime(2026, 12, 1, 12, 0, tzinfo=dt.timezone.utc)


def make_context(root):
    state = root / 'baloot-state'
    watchdog = state / 'watchdog'
    watchdog.mkdir(parents=True)
    context = dict(
        A=str(root), S=str(state), W=str(watchdog), Path=Path, json=json, os=os,
        re=re, now=NOW, alerts={}, sources={}, outcomes={}, inhibited_keys=set(),
        incidents={}, current_source='watchdog-plan-action', source_start={},
    )
    context['capture_source'] = lambda: None
    context['parse'] = lambda value: dt.datetime.strptime(
        value, '%Y-%m-%dT%H:%M:%SZ'
    ).replace(tzinfo=dt.timezone.utc)
    context['mins'] = lambda value: (context['now'] - value).total_seconds() / 60
    return context


def state_path(context):
    return Path(context['S']) / 'owner-telegram-state.json'


def save_owner(context, rows):
    state_path(context).write_text(json.dumps({'questions': rows}))


def row(operation_id='operation-1', phase='notification', reason='notification-pending',
        age=20, status='answered', **changes):
    result = {
        'id': operation_id, 'status': status, 'phase': phase, 'reason_code': reason,
        'last_transition_at': (NOW - dt.timedelta(minutes=age)).isoformat().replace('+00:00', 'Z'),
        'question': 'private question fixture', 'callback_data': 'callback-secret',
        'chat_id': 'credential-shaped-secret',
    }
    result.update(changes)
    return result


def alert_key(operation_id, phase='notification', reason='notification-pending'):
    digest = hashlib.sha256(operation_id.encode('utf-8')).hexdigest()[:16]
    return f'owner-op-{digest}-{phase}-{reason}'


class StalledOperationAlerts(unittest.TestCase):
    def test_stale_operation_reaches_real_publication(self):
        with tempfile.TemporaryDirectory() as temporary:
            context = make_context(Path(temporary))
            save_owner(context, {'q': row()})
            publish(context, True)
            key = alert_key('operation-1')
            self.assertEqual(context['outcomes']['owner-operations'], 'healthy')
            expected = 'owner operation stalled; phase=notification; reason=notification-pending; age_minutes=20'
            self.assertIn(f'WARN {key}: {expected}', (Path(context['S']) / 'ALERTS.open').read_text())
            published = json.loads((Path(context['W']) / 'state.json').read_text())
            self.assertEqual(published[key]['msg'], expected)
            self.assertEqual(published[key]['source'], 'owner-operations')
            self.assertEqual(context['sources'][key], 'owner-operations')
            self.assertEqual(published[key]['incident'], {
                'operation_sha256': hashlib.sha256(b'operation-1').hexdigest(),
                'phase': 'notification', 'reason_code': 'notification-pending',
            })

    def test_stale_worker_recording_row_alerts_with_exact_text(self):
        with tempfile.TemporaryDirectory() as temporary:
            context = make_context(Path(temporary))
            save_owner(context, {
                'q': row('worker-recording', phase='recording', reason='operation-recovery',
                         status='worker-recording', age=20),
            })
            publish(context, True)
            expected = 'owner operation stalled; phase=recording; reason=operation-recovery; age_minutes=20'
            key = alert_key('worker-recording', 'recording', 'operation-recovery')
            opened = (Path(context['S']) / 'ALERTS.open').read_text()
            self.assertEqual(opened.strip(), f'WARN {key}: {expected}')

    def test_stale_operation_rearmed_row_alerts_with_exact_text(self):
        with tempfile.TemporaryDirectory() as temporary:
            context = make_context(Path(temporary))
            save_owner(context, {
                'q': row('rearmed', phase='completion', reason='operation-rearmed',
                         status='answered', age=20),
            })
            publish(context, True)
            expected = 'owner operation stalled; phase=completion; reason=operation-rearmed; age_minutes=20'
            key = alert_key('rearmed', 'completion', 'operation-rearmed')
            opened = (Path(context['S']) / 'ALERTS.open').read_text()
            self.assertEqual(opened.strip(), f'WARN {key}: {expected}')

    def test_non_utc_transition_timestamp_is_unavailable_with_exact_text(self):
        with tempfile.TemporaryDirectory() as temporary:
            context = make_context(Path(temporary))
            save_owner(context, {'q': row(last_transition_at='2026-12-01T11:30:00+03:00')})
            publish(context, True)
            expected = 'owner operation state unavailable; stall observation incomplete'
            opened = (Path(context['S']) / 'ALERTS.open').read_text()
            self.assertEqual(
                opened.strip(), f'WARN owner-operations-unavailable: {expected}',
            )

    def test_alerts_never_publish_question_or_secret_bytes(self):
        with tempfile.TemporaryDirectory() as temporary:
            context = make_context(Path(temporary))
            save_owner(context, {'q': row()})
            publish(context, True)
            records = ''.join(path.read_text() for path in (
                Path(context['S']) / 'ALERTS.open', Path(context['S']) / 'ALERTS.log',
                Path(context['W']) / 'state.json', Path(context['W']) / 'outbox.txt',
            ) if path.exists())
            for private in ('private question fixture', 'callback-secret', 'credential-shaped-secret'):
                self.assertNotIn(private, records)

    def test_fresh_and_completed_operations_do_not_alert(self):
        with tempfile.TemporaryDirectory() as temporary:
            context = make_context(Path(temporary))
            save_owner(context, {
                'fresh': row('fresh', age=14),
                'complete': row('complete', phase='complete', reason='operation-complete',
                                status='answered', last_transition_at=None),
            })
            publish(context, True)
            opened = (Path(context['S']) / 'ALERTS.open').read_text()
            self.assertNotIn('owner-op-', opened)
            self.assertNotIn('owner-operations-unavailable', opened)
            self.assertEqual(context['outcomes']['owner-operations'], 'healthy')

    def test_stall_threshold_exact_text_boundary(self):
        with tempfile.TemporaryDirectory() as temporary:
            context = make_context(Path(temporary))
            save_owner(context, {'fresh': row('fresh', age=14, last_transition_at=(
                NOW - dt.timedelta(minutes=14, seconds=59)).isoformat().replace('+00:00', 'Z'))})
            publish(context, True)
            self.assertNotIn('owner-op-', (Path(context['S']) / 'ALERTS.open').read_text())
            save_owner(context, {'stale': row('stale', age=15)})
            publish(context, True)
            expected = 'owner operation stalled; phase=notification; reason=notification-pending; age_minutes=15'
            self.assertIn(expected, (Path(context['S']) / 'ALERTS.open').read_text())
            state = json.loads((Path(context['W']) / 'state.json').read_text())
            self.assertEqual(state[alert_key('stale')]['msg'], expected)

    def test_two_operations_are_independently_deduplicated(self):
        with tempfile.TemporaryDirectory() as temporary:
            context = make_context(Path(temporary))
            save_owner(context, {'one': row('one'), 'two': row('two')})
            publish(context, True)
            alerts = json.loads((Path(context['W']) / 'state.json').read_text())
            one = alert_key('one')
            two = alert_key('two')
            self.assertNotEqual(one, two)
            self.assertNotEqual(alerts[one]['incident'], alerts[two]['incident'])

    def test_whitespace_newline_id_is_one_safe_alert_key(self):
        with tempfile.TemporaryDirectory() as temporary:
            context = make_context(Path(temporary))
            operation_id = 'id with\nnewline'
            save_owner(context, {'q': row(operation_id)})
            publish(context, True)
            key = alert_key(operation_id)
            self.assertRegex(key, r'^owner-op-[0-9a-f]{16}-notification-notification-pending$')
            self.assertIn(key, (Path(context['S']) / 'ALERTS.open').read_text())

    def test_phase_change_opens_new_incident(self):
        with tempfile.TemporaryDirectory() as temporary:
            context = make_context(Path(temporary))
            save_owner(context, {'q': row()})
            publish(context, True)
            old = alert_key('operation-1')
            context['alerts'] = {}
            context['sources'] = {}
            context['outcomes'] = {}
            context['incidents'] = {}
            save_owner(context, {'q': row(phase='completion')})
            publish(context, True)
            current = alert_key('operation-1', 'completion')
            opened = (Path(context['S']) / 'ALERTS.open').read_text()
            self.assertIn(current, opened)
            self.assertNotIn(old, opened)
            self.assertIn(f'RESOLVED {old}', (Path(context['S']) / 'ALERTS.log').read_text())
            saved = json.loads((Path(context['W']) / 'state.json').read_text())
            self.assertEqual(saved[current]['incident']['phase'], 'completion')

    def test_completed_operation_resolves_prior_alert(self):
        with tempfile.TemporaryDirectory() as temporary:
            context = make_context(Path(temporary))
            save_owner(context, {'q': row()})
            publish(context, True)
            key = alert_key('operation-1')
            context['alerts'] = {}
            context['sources'] = {}
            context['outcomes'] = {}
            context['incidents'] = {}
            save_owner(context, {'q': row(phase='complete', reason='operation-complete')})
            publish(context, True)
            self.assertNotIn(key, (Path(context['S']) / 'ALERTS.open').read_text())
            self.assertNotIn('owner-operations-unavailable',
                             (Path(context['S']) / 'ALERTS.open').read_text())
            self.assertEqual(context['outcomes']['owner-operations'], 'healthy')
            self.assertIn(f'RESOLVED {key}', (Path(context['S']) / 'ALERTS.log').read_text())

    def test_stale_delivery_alert_text_and_state_never_claim_undelivered(self):
        with tempfile.TemporaryDirectory() as temporary:
            context = make_context(Path(temporary))
            save_owner(context, {
                'sending': row('sending', phase='delivery', reason='delivery-pending', status='sending'),
                'uncertain': row('uncertain', phase='delivery', reason='delivery-uncertain', status='uncertain'),
            })
            publish(context, True)
            expected = 'delivery outcome needs reconciliation; do not resend'
            opened = (Path(context['S']) / 'ALERTS.open').read_text()
            self.assertEqual(opened.count(expected), 2)
            state = json.loads((Path(context['W']) / 'state.json').read_text())
            self.assertTrue(all(item['msg'] == expected for item in state.values()))
            self.assertNotIn('undelivered', json.dumps(state).lower())
            requests = json.loads(state_path(context).read_text())['questions']
            self.assertEqual(requests['sending']['status'], 'sending')
            self.assertEqual(requests['uncertain']['status'], 'uncertain')
            context['alerts'] = {}
            context['sources'] = {}
            context['outcomes'] = {}
            context['incidents'] = {}
            publish(context, True)
            outbox = Path(context['W']) / 'outbox.txt'
            self.assertEqual(outbox.read_text().count(expected), 2)

    def test_stale_sent_delivery_row_does_not_alert(self):
        with tempfile.TemporaryDirectory() as temporary:
            context = make_context(Path(temporary))
            save_owner(context, {'q': row(phase='delivery', reason='delivery-pending', status='sent')})
            publish(context, True)
            opened = (Path(context['S']) / 'ALERTS.open').read_text()
            self.assertNotIn('owner-op-', opened)
            self.assertNotIn('owner-operations-unavailable', opened)

    def test_sent_notification_phase_still_alerts(self):
        with tempfile.TemporaryDirectory() as temporary:
            context = make_context(Path(temporary))
            save_owner(context, {'q': row(status='sent')})
            publish(context, True)
            self.assertIn('owner operation stalled;', (Path(context['S']) / 'ALERTS.open').read_text())

    def test_missing_status_and_legacy_phase_are_ignored(self):
        with tempfile.TemporaryDirectory() as temporary:
            context = make_context(Path(temporary))
            legacy = {'id': 'legacy', 'status': 'answered'}
            save_owner(context, {'missing': {'id': 'missing'}, 'none': {'status': None}, 'legacy': legacy})
            publish(context, True)
            opened = (Path(context['S']) / 'ALERTS.open').read_text()
            self.assertNotIn('owner-op-', opened)
            self.assertNotIn('owner-operations-unavailable', opened)

    def test_unavailable_state_uses_fixed_alert_and_unknown_outcome(self):
        with tempfile.TemporaryDirectory() as temporary:
            context = make_context(Path(temporary))
            state_path(context).write_bytes(b'{bad json')
            publish(context, True)
            expected = 'owner operation state unavailable; stall observation incomplete'
            self.assertEqual(context['outcomes']['owner-operations'], 'unknown')
            opened = (Path(context['S']) / 'ALERTS.open').read_text()
            self.assertIn(f'WARN owner-operations-unavailable: {expected}', opened)
            state = json.loads((Path(context['W']) / 'state.json').read_text())
            self.assertEqual(state['owner-operations-unavailable']['sev'], 'WARN')
            self.assertEqual(state['owner-operations-unavailable']['msg'], expected)
            self.assertEqual(state['owner-operations-unavailable']['source'], 'owner-operations')

    def test_unreadable_state_is_carried_and_source_is_owner_operations(self):
        with tempfile.TemporaryDirectory() as temporary:
            context = make_context(Path(temporary))
            save_owner(context, {'q': row()})
            publish(context, True)
            previous = alert_key('operation-1')
            context['alerts'] = {}
            context['sources'] = {}
            context['outcomes'] = {}
            context['incidents'] = {}
            state_path(context).write_bytes(b'bad')
            publish(context, True)
            opened = (Path(context['S']) / 'ALERTS.open').read_text()
            self.assertIn(previous, opened)
            self.assertIn('owner-operations-unavailable', opened)
            self.assertNotIn(f'RESOLVED {previous}', (Path(context['S']) / 'ALERTS.log').read_text())

    def test_unknown_outcome_carries_untagged_prior_incident(self):
        with tempfile.TemporaryDirectory() as temporary:
            context = make_context(Path(temporary))
            context['alerts']['legacy-untagged'] = ('WARN', 'previous alert')
            context['incidents']['legacy-untagged'] = {'legacy': 'incident'}
            publish(context, True)
            context['alerts'] = {}
            context['incidents'] = {}
            context['sources'] = {}
            context['outcomes'] = {}
            state_path(context).write_bytes(b'{')
            publish(context, True)
            opened = (Path(context['S']) / 'ALERTS.open').read_text()
            self.assertIn('legacy-untagged', opened)
            self.assertNotIn('RESOLVED legacy-untagged',
                             (Path(context['S']) / 'ALERTS.log').read_text())

    def test_oserror_state_is_unavailable_and_prior_alert_carried(self):
        with tempfile.TemporaryDirectory() as temporary:
            context = make_context(Path(temporary))
            save_owner(context, {'q': row()})
            publish(context, True)
            previous = alert_key('operation-1')
            context['alerts'] = {}
            context['sources'] = {}
            context['outcomes'] = {}
            context['incidents'] = {}
            state_path(context).unlink()
            state_path(context).symlink_to(Path(temporary) / 'missing-target')
            publish(context, True)
            opened = (Path(context['S']) / 'ALERTS.open').read_text()
            self.assertIn(previous, opened)
            self.assertIn('owner-operations-unavailable', opened)

    def test_unreadable_symlink_target_publishes_exact_unavailable_alert(self):
        with tempfile.TemporaryDirectory() as temporary:
            context = make_context(Path(temporary))
            blocked = Path(temporary) / 'blocked'
            blocked.mkdir()
            target = blocked / 'owner-state'
            target.mkdir()
            state_path(context).symlink_to(target, target_is_directory=True)
            blocked.chmod(0)
            try:
                publish(context, True)
            finally:
                blocked.chmod(0o700)
            state = json.loads((Path(context['W']) / 'state.json').read_text())
            expected = 'owner operation state unavailable; stall observation incomplete'
            self.assertEqual(state['owner-operations-unavailable']['msg'], expected)

    def test_directory_and_symlink_state_are_unavailable(self):
        for kind in ('directory', 'symlink'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as temporary:
                context = make_context(Path(temporary))
                path = state_path(context)
                if kind == 'directory':
                    path.mkdir()
                else:
                    target = Path(temporary) / 'target.json'
                    target.write_text(json.dumps({'questions': {}}))
                    path.symlink_to(target)
                publish(context, True)
                self.assertEqual(context['outcomes']['owner-operations'], 'unknown')
                self.assertIn('owner-operations-unavailable',
                              (Path(context['S']) / 'ALERTS.open').read_text())

    def test_dangling_symlink_and_fifo_are_unavailable_without_hang(self):
        import os
        with tempfile.TemporaryDirectory() as temporary:
            context = make_context(Path(temporary))
            state_path(context).symlink_to(Path(temporary) / 'absent')
            publish(context, True)
            self.assertEqual(context['outcomes']['owner-operations'], 'unknown')
        if not hasattr(os, 'mkfifo'):
            self.skipTest('FIFO is unavailable on this platform')
        with tempfile.TemporaryDirectory() as temporary:
            context = make_context(Path(temporary))
            os.mkfifo(state_path(context))
            worker = threading.Thread(target=publish, args=(context, True), daemon=True)
            worker.start()
            worker.join(timeout=2)
            self.assertFalse(worker.is_alive(), 'FIFO observation blocked')
            self.assertEqual(context['outcomes']['owner-operations'], 'unknown')

    def test_snapshot_limit_exact_boundary(self):
        from watchdog_parts.owner_operations import collect
        with tempfile.TemporaryDirectory() as temporary:
            context = make_context(Path(temporary))
            target = state_path(context)
            valid = b'{"questions":{}}'
            target.write_bytes(valid + b' ' * (4 * 1024 * 1024 - len(valid)))
            alerts, _ = collect(context['S'], NOW, context)
            self.assertEqual(alerts, {})
            target.write_bytes(valid + b' ' * (4 * 1024 * 1024 + 1 - len(valid)))
            context['outcomes'] = {}
            alerts, _ = collect(context['S'], NOW, context)
            self.assertEqual(alerts['owner-operations-unavailable'][1],
                             'owner operation state unavailable; stall observation incomplete')

    def test_deep_json_is_unavailable_without_recursion_escape(self):
        for depth in (2000, 100000):
            with self.subTest(depth=depth), tempfile.TemporaryDirectory() as temporary:
                context = make_context(Path(temporary))
                state_path(context).write_bytes(
                    b'{"questions":' + b'[' * depth + b']' * depth + b'}'
                )
                publish(context, True)
                self.assertEqual(context['outcomes']['owner-operations'], 'unknown')

    def test_missing_timestamp_is_unavailable_for_stale_candidate(self):
        with tempfile.TemporaryDirectory() as temporary:
            context = make_context(Path(temporary))
            save_owner(context, {'q': row(last_transition_at=None)})
            publish(context, True)
            self.assertEqual(context['outcomes']['owner-operations'], 'unknown')

    def test_unhashable_status_is_unavailable(self):
        with tempfile.TemporaryDirectory() as temporary:
            context = make_context(Path(temporary))
            save_owner(context, {'q': row(status=['answered'])})
            publish(context, True)
            self.assertEqual(context['outcomes']['owner-operations'], 'unknown')

    def test_warn_is_republished_after_cooldown(self):
        with tempfile.TemporaryDirectory() as temporary:
            context = make_context(Path(temporary))
            save_owner(context, {'q': row()})
            publish(context, True)
            context['alerts'] = {}
            context['sources'] = {}
            context['outcomes'] = {}
            context['incidents'] = {}
            publish(context, True)
            outbox = Path(context['W']) / 'outbox.txt'
            self.assertEqual(outbox.read_text().count('owner operation stalled;'), 1)
            context['now'] += dt.timedelta(minutes=180)
            context['alerts'] = {}
            context['sources'] = {}
            context['outcomes'] = {}
            context['incidents'] = {}
            publish(context, True)
            self.assertEqual(outbox.read_text().count('owner operation stalled;'), 2)

    def test_unknown_phase_reason_status_and_timestamp_are_unavailable(self):
        cases = [
            row(phase='unknown'), row(reason='unknown'), row(status='unknown'),
            row(last_transition_at='2026-12-01T11:00:00'),
            row(last_transition_at='2026-12-01T11:00:00+00:00'),
            row(last_transition_at='not-a-date'),
        ]
        for item in cases:
            with self.subTest(item=item):
                with tempfile.TemporaryDirectory() as temporary:
                    context = make_context(Path(temporary))
                    save_owner(context, {'q': item})
                    publish(context, True)
                    self.assertEqual(context['outcomes']['owner-operations'], 'unknown')
                    self.assertIn('owner operation state unavailable; stall observation incomplete',
                                  (Path(context['S']) / 'ALERTS.open').read_text())

    def test_unknown_status_is_unavailable(self):
        with tempfile.TemporaryDirectory() as temporary:
            context = make_context(Path(temporary))
            save_owner(context, {'q': row(status='unrecognized-status')})
            publish(context, True)
            self.assertIn('owner-operations-unavailable',
                          (Path(context['S']) / 'ALERTS.open').read_text())

    def test_state_decoding_is_strict_utf8(self):
        with tempfile.TemporaryDirectory() as temporary:
            context = make_context(Path(temporary))
            payload = json.dumps({'questions': {'q': row()}}).encode('utf-8')
            damaged = bytearray(payload)
            damaged[damaged.index(b'private')] = 0xff
            state_path(context).write_bytes(damaged)
            publish(context, True)
            self.assertEqual(context['outcomes']['owner-operations'], 'unknown')
        with tempfile.TemporaryDirectory() as temporary:
            context = make_context(Path(temporary))
            state_path(context).write_bytes(json.dumps({'questions': {}}).encode('utf-16'))
            publish(context, True)
            self.assertEqual(context['outcomes']['owner-operations'], 'unknown')
        with tempfile.TemporaryDirectory() as temporary:
            context = make_context(Path(temporary))
            state_path(context).write_bytes(json.dumps({'questions': {}}).encode('utf-8'))
            publish(context, True)
            self.assertEqual(context['outcomes']['owner-operations'], 'healthy')

    def test_non_object_roots_are_unavailable(self):
        for payload in (b'[1]', b'null'):
            with self.subTest(payload=payload):
                with tempfile.TemporaryDirectory() as temporary:
                    context = make_context(Path(temporary))
                    state_path(context).write_bytes(payload)
                    publish(context, True)
                    self.assertEqual(context['outcomes']['owner-operations'], 'unknown')

    def test_missing_state_is_successful_empty_observation(self):
        with tempfile.TemporaryDirectory() as temporary:
            context = make_context(Path(temporary))
            publish(context, True)
            self.assertEqual(context['outcomes']['owner-operations'], 'healthy')
            self.assertNotIn('owner-operations-unavailable', context['alerts'])

    def test_helper_none_snapshot_is_successful_empty_observation(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as temporary:
            context = make_context(Path(temporary))
            save_owner(context, {'q': row()})
            with patch('sup.repair_lifecycle.records.read', return_value=None):
                publish(context, True)
            self.assertEqual(context['outcomes']['owner-operations'], 'healthy')
            self.assertNotIn('owner-op-', (Path(context['S']) / 'ALERTS.open').read_text())

    def test_intermediate_publication_does_not_collect_owner_state(self):
        with tempfile.TemporaryDirectory() as temporary:
            context = make_context(Path(temporary))
            save_owner(context, {'q': row()})
            publish(context, False)
            self.assertNotIn('owner-operations', context['outcomes'])
            self.assertNotIn('owner-op-', (Path(context['S']) / 'ALERTS.open').read_text())

    def test_non_string_operation_id_is_unavailable(self):
        with tempfile.TemporaryDirectory() as temporary:
            context = make_context(Path(temporary))
            save_owner(context, {'q': row(operation_id=4)})
            publish(context, True)
            self.assertEqual(context['outcomes']['owner-operations'], 'unknown')
            self.assertIn('owner-operations-unavailable',
                          (Path(context['S']) / 'ALERTS.open').read_text())

    def test_future_timestamp_does_not_alert(self):
        with tempfile.TemporaryDirectory() as temporary:
            context = make_context(Path(temporary))
            save_owner(context, {'q': row(last_transition_at=(
                NOW + dt.timedelta(minutes=10)).isoformat().replace('+00:00', 'Z'))})
            publish(context, True)
            self.assertNotIn('owner-op-', (Path(context['S']) / 'ALERTS.open').read_text())

    def test_malformed_document_and_row_shapes_are_unavailable(self):
        payloads = (
            b'{}',
            b'{"questions": []}',
            b'{"questions": {"q": []}}',
        )
        for payload in payloads:
            with self.subTest(payload=payload), tempfile.TemporaryDirectory() as temporary:
                context = make_context(Path(temporary))
                state_path(context).write_bytes(payload)
                publish(context, True)
                self.assertEqual(context['outcomes']['owner-operations'], 'unknown')
                opened = (Path(context['S']) / 'ALERTS.open').read_text()
                self.assertIn(
                    'WARN owner-operations-unavailable: '
                    'owner operation state unavailable; stall observation incomplete',
                    opened,
                )

    def test_explicit_null_phase_is_unavailable_but_legacy_absence_is_ignored(self):
        with tempfile.TemporaryDirectory() as temporary:
            context = make_context(Path(temporary))
            save_owner(context, {
                'legacy': {'id': 'legacy', 'status': 'answered'},
                'null-phase': row('null-phase', phase=None),
            })
            publish(context, True)
            opened = (Path(context['S']) / 'ALERTS.open').read_text()
            self.assertIn('owner-operations-unavailable', opened)
            self.assertNotIn(alert_key('legacy'), opened)

    def test_stall_threshold_applies_to_each_nonterminal_phase(self):
        cases = (
            ('delivery', 'delivery-pending', 'sending'),
            ('recording', 'operation-recovery', 'recording'),
            ('completion', 'operation-recovery', 'answered'),
            ('notification', 'notification-pending', 'answered'),
        )
        for phase, reason, status in cases:
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as temporary:
                context = make_context(Path(temporary))
                save_owner(context, {
                    'q': row(phase=phase, reason=reason, status=status, age=15),
                })
                publish(context, True)
                message = (
                    'delivery outcome needs reconciliation; do not resend'
                    if phase == 'delivery'
                    else f'owner operation stalled; phase={phase}; reason={reason}; age_minutes=15'
                )
                self.assertIn(
                    f'WARN {alert_key("operation-1", phase, reason)}: {message}',
                    (Path(context['S']) / 'ALERTS.open').read_text(),
                )


if __name__ == '__main__':
    unittest.main()
