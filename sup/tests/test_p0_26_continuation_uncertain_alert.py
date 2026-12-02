"""Legacy continuation deliveries remain visible to the watchdog."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from watchdog_parts.publication import publish
from sup.tests.test_p0_29_stalled_alerts import alert_key, make_context, save_owner, state_path


class LegacyContinuationAlerts(unittest.TestCase):
    def test_unphased_nonterminal_delivery_alerts_immediately(self):
        for status, reason in (('sending', 'delivery-pending'), ('uncertain', 'delivery-uncertain')):
            with self.subTest(status=status), tempfile.TemporaryDirectory() as temporary:
                context = make_context(Path(temporary))
                operation_id = f'legacy-{status}'
                save_owner(context, {
                    'q': {
                        'id': operation_id,
                        'status': status,
                        'last_transition_at': 'not-a-timestamp',
                    },
                })
                publish(context, True)
                key = alert_key(operation_id, 'delivery', reason)
                message = 'delivery outcome needs reconciliation; do not resend'
                opened = (Path(context['S']) / 'ALERTS.open').read_text()
                self.assertEqual(opened.strip(), f'WARN {key}: {message}')
                saved = json.loads((Path(context['W']) / 'state.json').read_text())
                self.assertEqual(saved[key]['msg'], message)
                self.assertEqual(saved[key]['incident']['reason_code'], reason)
                self.assertEqual(context['outcomes']['owner-operations'], 'healthy')

    def test_unphased_sent_and_answered_rows_stay_ignored(self):
        with tempfile.TemporaryDirectory() as temporary:
            context = make_context(Path(temporary))
            save_owner(context, {
                status: {'id': status, 'status': status}
                for status in ('sent', 'answered', 'recording')
            })
            publish(context, True)
            opened = (Path(context['S']) / 'ALERTS.open').read_text()
            self.assertNotIn('owner-op-', opened)
            self.assertNotIn('owner-operations-unavailable', opened)
            self.assertEqual(context['outcomes']['owner-operations'], 'healthy')

    def test_unphased_delivery_row_without_identity_is_unavailable(self):
        for operation in ({'status': 'sending'}, {'id': 7, 'status': 'uncertain'}):
            with self.subTest(operation=operation), tempfile.TemporaryDirectory() as temporary:
                context = make_context(Path(temporary))
                save_owner(context, {'q': operation})
                publish(context, True)
                opened = (Path(context['S']) / 'ALERTS.open').read_text()
                self.assertEqual(context['outcomes']['owner-operations'], 'unknown')
                self.assertIn(
                    'WARN owner-operations-unavailable: '
                    'owner operation state unavailable; stall observation incomplete',
                    opened,
                )

    def test_explicit_null_phase_remains_unavailable(self):
        with tempfile.TemporaryDirectory() as temporary:
            context = make_context(Path(temporary))
            save_owner(context, {'q': {
                'id': 'null-phase',
                'status': 'uncertain',
                'phase': None,
                'reason_code': 'delivery-uncertain',
            }})
            publish(context, True)
            opened = (Path(context['S']) / 'ALERTS.open').read_text()
            self.assertIn('owner-operations-unavailable', opened)
            self.assertNotIn(alert_key('null-phase', 'delivery', 'delivery-uncertain'), opened)

    def test_uncertain_continuation_is_not_replayed_and_alerts(self):
        from owner_continuation import ask_stopped
        from pr_lifecycle import save
        from sup.tests.owner_fixture import write
        from sup.tests.test_owner_telegram import FakeTransport
        import owner_telegram as telegram

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            context = make_context(root)
            state = Path(context['S'])
            (state / 'fixcount-1726').write_text('10')
            (state / 'fix-round-limit').write_text('3')
            (state / 'ESCALATE-1726').write_text('1726 nochange-owner incident\n')
            save(state / 'pr-lifecycle-1726.json', {
                'count': 3,
                'epoch': 0,
                'stopped': True,
                'grant': '',
                'signature': '',
                'regate': '',
            })
            write(root)
            config = root / 'fake.env'
            config.write_text('TELEGRAM_BOT_TOKEN=FAKE_TOKEN\nTELEGRAM_CHAT_ID=123\n')
            config.chmod(0o600)
            transport = FakeTransport()
            transport.failures.append(OSError('injected transport failure'))
            bridge = telegram.Bridge(
                state, root / 'ledger', root / 'chain.tsv', root / 'plan.json',
                config, transport=transport, sleep=lambda _: None,
            )
            patcher = patch.object(telegram.Bridge, 'release_generation', return_value='a' * 64)
            patcher.start()
            self.addCleanup(patcher.stop)

            def owner_ask(command, **_kwargs):
                key, question = command[2:]
                try:
                    bridge.ask(key, question)
                except telegram.Refused:
                    return telegram.subprocess.CompletedProcess(command, 1)
                self.fail('injected transport failure did not refuse delivery')

            with patch('subprocess.run', side_effect=owner_ask) as run:
                with self.assertRaisesRegex(
                    ValueError, 'canonical continuation delivery uncertain; see owner outbox'
                ):
                    ask_stopped(state, 1726)
                before = json.loads(state_path(context).read_text())['questions']
                row_id = next(iter(before))
                before_row = dict(before[row_id])
                before_row.pop('phase', None)
                before_row.pop('reason_code', None)
                before[row_id] = before_row
                state_path(context).write_text(json.dumps({'questions': before}))
                with self.assertRaisesRegex(
                    ValueError, 'continuation delivery uncertain; operator reconciliation required'
                ):
                    ask_stopped(state, 1726)
                run.assert_called_once()
            publish(context, True)
            key = alert_key(before_row['id'], 'delivery', 'delivery-uncertain')
            message = 'delivery outcome needs reconciliation; do not resend'
            self.assertEqual(transport.calls[0][0], 'sendMessage')
            self.assertEqual(
                (Path(context['S']) / 'ALERTS.open').read_text().strip(),
                f'WARN {key}: {message}',
            )
            saved = json.loads((Path(context['W']) / 'state.json').read_text())
            self.assertEqual(saved[key]['msg'], message)
            self.assertEqual(saved[key]['incident']['reason_code'], 'delivery-uncertain')


if __name__ == '__main__':
    unittest.main()
