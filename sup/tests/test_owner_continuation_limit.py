"""Caller-level regressions for the shared repair round limit parser."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from repair_lifecycle.api import read_limit
from pr_lifecycle import load, save, claim_mutex, verified_continuation_locked
from sup.tests.repair_round_fixture import RoundFixture
from owner_continuation import ask_stopped


class LimitCases(RoundFixture, unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = Path(temp.name)
        self.limit = self.state / 'fix-round-limit'

    def stopped(self, pr=7):
        RoundFixture.setUp(self)
        self.limit = self.state / 'fix-round-limit'
        self.adopt(5)
        self.rpc('checkpoint', kind='round-limit', inputs_sha256='a' * 64)
        row = load(self.state, pr)
        (self.state / f'ESCALATE-{pr}').write_text(f'{pr} nochange-owner incident\n')
        save(self.state / f'pr-lifecycle-{pr}.json', row)
        return self

    def test_missing_default_and_valid_tokens(self):
        self.assertEqual(read_limit(self.state), 5)
        for token, expected in ((b'1', 1), (b'5\n', 5), (b'1000', 1000)):
            with self.subTest(token=token):
                self.limit.write_bytes(token)
                self.assertEqual(read_limit(self.state), expected)

    def test_ask_stopped_strict_ascii_grammar_and_no_side_effects(self):
        self.stopped()
        with patch('subprocess.run') as delivery:
            for token in (b' 5', b'5 ', b'+5', b'5\r\n', b'-5', b'5x', b'',
                          '٥'.encode(), b'1' * 65, b'0', b'1001'):
                with self.subTest(token=token):
                    self.limit.write_bytes(token)
                    with self.assertRaisesRegex(ValueError, '^invalid repair round limit$'):
                        ask_stopped(self.state, 7)
                    self.assertFalse(list(self.state.glob('owner-continue-ask-*.json')))
                    self.assertFalse((self.state / 'owner-telegram-state.json').exists())
            delivery.assert_not_called()

    def test_ask_stopped_whitespace_and_empty_are_refused(self):
        self.stopped()
        for token in (b'  7 ', b''):
            self.limit.write_bytes(token)
            with self.assertRaisesRegex(ValueError, '^invalid repair round limit$'):
                ask_stopped(self.state, 7)
            self.assertFalse(list(self.state.glob('owner-continue-ask-*.json')))

    def test_owner_continuation_bypass_mutation(self):
        self.stopped()
        self.limit.write_text('1001')
        with patch('subprocess.run') as delivery:
            with self.assertRaisesRegex(ValueError, '^invalid repair round limit$'):
                ask_stopped(self.state, 7)
        delivery.assert_not_called()
        self.assertFalse(list(self.state.glob('owner-continue-ask-*.json')))

    def test_no_follow_refusal_through_owner_entry(self):
        self.stopped()
        target = self.state / 'target'
        target.write_bytes(b'5')
        self.limit.unlink()
        self.limit.symlink_to(target)
        with patch('subprocess.run') as delivery, self.assertRaisesRegex(ValueError, '^invalid repair round limit$'):
            ask_stopped(self.state, 7)
        delivery.assert_not_called()
        self.assertEqual(target.read_bytes(), b'5')
        self.assertFalse(list(self.state.glob('owner-continue-ask-*.json')))

    def test_regular_file_refusal_uses_real_records_read_path(self):
        self.stopped()
        self.limit.unlink()
        fifo = self.state / 'fix-round-limit'
        os.mkfifo(fifo)
        fd = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)
        try:
            os.write(fd, b'5\n')
            try:
                ask_stopped(self.state, 7)
            except BlockingIOError as error:
                self.fail(f'FIFO mutation exposed distinct {type(error).__name__}: {error}')
            except ValueError as error:
                self.assertEqual(str(error), 'invalid repair round limit')
            else:
                self.fail('FIFO limit was accepted')
        finally:
            os.close(fd)
        self.assertFalse(list(self.state.glob('owner-continue-ask-*.json')))

    def test_pr_lifecycle_bypass_mutation_refuses_and_does_not_relock(self):
        self.stopped()
        from sup.tests.test_repair_continuation_contract import Continuation
        grant_fixture = Continuation('runTest')
        grant_fixture.setUp()
        grant_fixture.adopt(5)
        grant_fixture.rpc('checkpoint', kind='round-limit', inputs_sha256='a' * 64)
        env, _ = grant_fixture.grant(allowance=1001)
        self.addCleanup(grant_fixture.doCleanups)
        self.state = grant_fixture.state
        self.limit = self.state / 'fix-round-limit'
        self.limit.write_text('1001')
        row = load(self.state, 7)
        calls = []
        original = __import__('pr_lifecycle').claim_mutex
        def counted(state, *args, **kwargs):
            calls.append(1)
            return original(state, *args, **kwargs)
        with patch.dict(os.environ, env), patch('pr_lifecycle.claim_mutex', side_effect=counted):
            with claim_mutex(self.state):
                self.assertIsNone(verified_continuation_locked(self.state, 7, row))
        self.assertEqual(calls, [])
        self.assertEqual(load(self.state, 7)['epoch'], 0)

    def test_watchdog_bypass_and_caller_visible_fallback(self):
        from sup.tests.test_watchdog_continuation_incidents import WatchdogContinuationIncidents
        case = WatchdogContinuationIncidents('runTest')
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.state = case.state
        (self.state / 'fix-round-limit').write_text('1001')
        from sup.tests.test_polish4_b2_watchdog import stamp
        (case.root / 'baloot-log.txt').write_text(''.join(stamp(i + 20) + ' [prep1] fixing PR #7\n' for i in range(4)))
        (self.state / 'fixcount-7').write_text('11')
        (self.state / 'owner-continue-7').write_text('{bad')
        scope = case.fixture.run_watchdog()
        self.assertIn('cycling-7', scope['incidents'])
        incident = scope['incidents']['cycling-7']
        self.assertEqual(incident['limit'], 5)

    def test_watchdog_whitespace_and_empty_fall_back_to_five(self):
        from sup.tests.test_watchdog_continuation_incidents import WatchdogContinuationIncidents
        case = WatchdogContinuationIncidents('runTest')
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.state = case.state
        from sup.tests.test_polish4_b2_watchdog import stamp
        (case.root / 'baloot-log.txt').write_text(''.join(stamp(i + 20) + ' [prep1] fixing PR #7\n' for i in range(4)))
        (self.state / 'fixcount-7').write_text('11')
        (self.state / 'owner-continue-7').write_text('{bad')
        for token in (b'  7 ', b''):
            (self.state / 'fix-round-limit').write_bytes(token)
            self.assertEqual(case.fixture.run_watchdog()['incidents']['cycling-7']['limit'], 5)


class AckBypass(unittest.TestCase):
    def test_ack_bypass_mutation_refuses_without_split_plan(self):
        from sup.tests.test_ack_current_round import AckSnapshot
        case = AckSnapshot('runTest')
        case.setUp()
        self.addCleanup(case.doCleanups)
        (case.state / 'fix-round-limit').write_text('1001')
        env, _ = case.current_grant(count=10)
        (case.state / 'fix-round-limit').write_text('1001')
        result = case.run_ack(env, trace=True)
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertIn('REFUSED', result.stderr)
        self.assertIn('resolved=0', result.stderr)
        self.assertFalse((case.state / 'split-7.md').exists())


class TelegramCallerLimits(unittest.TestCase):
    def setUp(self):
        from sup.tests.test_owner_telegram import Telegram
        self.case = Telegram('runTest')
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)

    def valid_authority(self):
        from sup.tests.test_repair_continuation_contract import Continuation
        from owner_continuation import question
        fixture = Continuation('runTest')
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.adopt(5)
        fixture.rpc('checkpoint', kind='round-limit', inputs_sha256='a' * 64)
        env, identity = fixture.grant(allowance=10)
        self.case.state = fixture.state
        self.case.bridge.state = fixture.state
        self.case.bridge.store = fixture.state / 'owner-telegram-state.json'
        self.case.bridge.ledger = Path(env['LEDGER'])
        self.case.bridge.chain = Path(env['OWNER_CHAIN'])
        row = load(fixture.state, 7)
        grant = json.loads((fixture.state / 'owner-continue-7').read_text())
        block = Path(env['LEDGER']).read_text().splitlines()[-1]
        q = dict(question=question('Khalid9814/baloot-platform', 7, 5, 10, row['incident_sha256']),
                 pending=dict(answer='اعتمد', update_id=10),
                 receipt=dict(block=block, reference=grant['evidence_url']))
        return fixture, row, q, dict(pr=7, checkpoint=5, allowance=10), identity

    def test_consume_continue_bypass_and_refused_tokens(self):
        fixture, row, q, fields, _identity = self.valid_authority()
        lock_api = self.case.bridge._owner_api
        real_locked = lock_api.locked
        for token in (b'1001', b'  7 ', b''):
            with self.subTest(token=token):
                (self.case.state / 'fix-round-limit').write_bytes(token)
                with patch.object(lock_api, 'locked', wraps=real_locked) as acquired:
                    with self.assertRaisesRegex(ValueError, '^invalid repair round limit$'):
                        self.case.bridge.consume_continue({}, q, fields)
                acquired.assert_called_once_with(self.case.state / '.claimlock.mutex')

    def test_continue_release_binding_refuses_through_real_entry(self):
        _fixture, row, q, _fields, identity = self.valid_authority()
        row.update(stopped=False, grant=identity)
        save(self.case.state / 'pr-lifecycle-7.json', row)
        marker = self.case.state / 'owner-continue-7'
        receipts = self.case.state / 'owner-grants'
        receipts.mkdir()
        (receipts / f'continue-7-{identity}.json').write_bytes(marker.read_bytes())
        for token in (b'1001', b'  7 ', b''):
            with self.subTest(token=token):
                (self.case.state / 'fix-round-limit').write_bytes(token)
                with self.assertRaisesRegex(ValueError, '^invalid repair round limit$'):
                    self.case.bridge.continue_release_binding(q, 7)


if __name__ == '__main__':
    unittest.main()
