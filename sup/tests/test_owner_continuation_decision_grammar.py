"""Continuation approval uses the exact button word at both authority boundaries."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))

from sup.tests.test_owner_telegram import Telegram
import owner_telegram as tg


REFUSAL = 'continuation approval must be literal اعتمد; fresh Telegram approval required'


class ContinuationDecisionGrammar(unittest.TestCase):
    def fixture(self):
        fixture = Telegram()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        return fixture

    def test_literal_callback_continuation_is_accepted(self):
        fixture = self.fixture()
        request = fixture.continuation_request()
        with patch.object(fixture.bridge, 'unhold') as release:
            fixture.deliver(fixture.update(request))
        self.assert_continue_release(fixture, release)

    def assert_continue_release(self, fixture, release):
        row = __import__('json').loads((fixture.state/'pr-lifecycle-1726.json').read_text())
        release.assert_called_once_with(1726, dict(
            grant=row['grant'], epoch=1,
            handled='ESCALATE-1726.handled-telegram-10',
            escalation_sha256=__import__('hashlib').sha256(
                b'1726 nochange-owner incident\n').hexdigest()))

    def test_release_binding_checks_bound_receipt_answer(self):
        fixture = self.fixture()
        request = fixture.defer_continue()
        data = fixture.bridge.load()
        q = data['questions'][request['id']]
        q['receipt']['block'] = q['receipt']['block'].replace('اعتمد', 'نعم')
        with self.assertRaisesRegex(tg.Refused, REFUSAL):
            fixture.bridge.continue_release_binding(q, 1726)

    def test_consumer_checks_bound_receipt_answer_before_mutation(self):
        fixture = self.fixture()
        request = fixture.continuation_request()
        q = fixture.stored_question(request)
        q['receipt'] = dict(block='CONTINUE-1726\n'+fixture.question+'\nنعم', line=1,
                            reference='ledger-1')
        before = (fixture.state/'pr-lifecycle-1726.json').read_bytes()
        fields = dict(pr=1726, checkpoint=10, allowance=3, incident_sha256='')
        with self.assertRaisesRegex(tg.Refused, REFUSAL):
            fixture.bridge.consume_continue({}, q, fields)
        self.assertEqual((fixture.state/'pr-lifecycle-1726.json').read_bytes(), before)
        self.assertFalse((fixture.state/'owner-continue-1726').exists())


if __name__ == '__main__':
    unittest.main()
