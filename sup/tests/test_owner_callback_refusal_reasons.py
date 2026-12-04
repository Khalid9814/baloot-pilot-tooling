"""Callback refusals retain their static validation codes in the audit."""
import sys
import unittest
from unittest.mock import patch

from sup.tests import test_owner_telegram as owner_tests


class CallbackRefusalReasons(unittest.TestCase):
    _test_api = owner_tests.Telegram._test_api
    setUp = owner_tests.Telegram.setUp
    make = owner_tests.Telegram.make
    request = owner_tests.Telegram.request
    update = owner_tests.Telegram.update

    def test_module_loader_collects_only_local_tests(self):
        module_tests = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
        self.assertEqual(module_tests.countTestCases(), 3)

    def test_callback_refusal_reasons_are_audited_and_acknowledged(self):
        request = self.request()
        cases = ('nonce', 'answer-contract', 'already-answered-or-not-sent',
                 'callback-id', 'callback-replay')
        for uid, reason in enumerate(cases, 10):
            with self.subTest(reason=reason):
                update = self.update(request, n=uid)
                callback = update['callback_query']
                if reason == 'nonce':
                    callback['data'] = 'ot:' + ('0' * 32) + ':a'
                elif reason == 'answer-contract':
                    callback['data'] = callback['data'][:-1] + 'B'
                elif reason == 'already-answered-or-not-sent':
                    data = self.bridge.load()
                    data['questions'][request['id']]['status'] = 'recorded'
                    self.bridge.save(data)
                elif reason == 'callback-id':
                    callback['id'] = ''
                    self.bridge.receive_updates([update])
                    rows = [self._test_api.json.loads(line) for line in
                            (self.state/'owner-telegram.audit.jsonl').read_text().splitlines()]
                    refusal = next(row for row in rows if row.get('event') == 'refused' and
                                   row.get('update_id') == uid)
                    self.assertEqual(refusal['reason'], 'callback-validation')
                    self.assertEqual(refusal['validation_reason'], reason)
                    self.assertEqual(self.bridge.load()['offset'], uid + 1)
                    self.assertNotIn(callback['id'], self.bridge.load()['callback_acks'])
                    continue
                elif reason == 'callback-replay':
                    data = self.bridge.load()
                    data.setdefault('callback_acks', []).append(callback['id'])
                    self.bridge.save(data)

                self.bridge.receive_updates([update])
                rows = [self._test_api.json.loads(line) for line in
                        (self.state/'owner-telegram.audit.jsonl').read_text().splitlines()]
                refusal = next(row for row in rows if row.get('event') == 'refused' and
                               row.get('update_id') == uid)
                self.assertEqual(refusal['reason'], 'callback-validation')
                self.assertEqual(refusal['validation_reason'], reason)
                self.assertEqual(self.bridge.load()['offset'], uid + 1)
                self.assertIn(callback['id'], self.bridge.load()['callback_acks'])
                question = self.bridge.load()['questions'][request['id']]
                self.assertNotIn('pending', question)
                self.assertNotIn('answer', question)
                if reason == 'already-answered-or-not-sent':
                    data = self.bridge.load()
                    data['questions'][request['id']]['status'] = 'sent'
                    self.bridge.save(data)

    def test_unknown_value_error_stays_malformed_update(self):
        request = self.request()
        update = self.update(request, n=10)
        with patch.object(self.bridge, 'button_reply', side_effect=ValueError('private arbitrary text')):
            self.bridge.receive_updates([update])
        row = self._test_api.json.loads((self.state/'owner-telegram.audit.jsonl').read_text().splitlines()[-1])
        self.assertEqual(row['reason'], 'callback-validation')
        self.assertEqual(row['validation_reason'], 'malformed-update')
        self.assertEqual([method for method, _ in self.transport.calls if method == 'answerCallbackQuery'],
                         ['answerCallbackQuery'])
        self.assertNotIn('pending', self.bridge.load()['questions'][request['id']])
        self.assertNotIn('private arbitrary text', (self.state/'owner-telegram.audit.jsonl').read_text())
