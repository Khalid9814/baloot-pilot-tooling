"""Arabic guidance for safely classified typed owner refusals."""
import importlib
import unittest

_support = importlib.import_module('sup.tests.test_owner_telegram')


class TypedRefusalGuidance(unittest.TestCase):
    make = _support.Telegram.make
    free_request = _support.Telegram.free_request
    typed_update = _support.Telegram.typed_update

    def setUp(self):
        _support.Telegram.setUp(self)

    def deliver(self, update):
        # Exercise the same poller entry used by getUpdates without network I/O.
        self.bridge.receive_updates([update])

    def notice(self, text):
        sent = [payload['text'] for method, payload in self.transport.calls
                if method == 'sendMessage']
        self.assertEqual(sent, [text])

    def test_reachable_typed_refusals_send_exact_arabic_guidance(self):
        expected = {
            'reply-message-id': 'لم يُسجّل جوابك؛ استخدم «رد» على رسالة السؤال الأصلي نفسها، ثم أعد إرسال جوابك.',
            'message-before-question': 'لم يُسجّل جوابك؛ رسالتك أقدم من السؤال. استخدم «رد» على السؤال الأصلي وأرسل جوابًا جديدًا.',
            'message-replay': 'لم يُسجّل جواب جديد؛ هذه الرسالة سُجّلت من قبل.',
        }
        for uid, code in enumerate(expected, 10):
            with self.subTest(code=code):
                self.transport.calls.clear()
                request = self.free_request()
                self.transport.calls.clear()
                update = self.typed_update(request, n=uid)
                if code == 'reply-message-id':
                    update['message']['reply_to_message']['message_id'] = False
                elif code == 'message-before-question':
                    update['message']['message_id'] = request['message_id']
                else:
                    data = self.bridge.load()
                    data['typed_message_ids'] = [update['message']['message_id']]
                    self.bridge.save(data)
                self.deliver(update)
                self.notice(expected[code])

    def test_guillemet_reply_gets_exact_guidance(self):
        self.transport.calls.clear()
        request = self.free_request()
        self.transport.calls.clear()
        update = self.typed_update(request, answer='جواب «مرفوض»')
        self.deliver(update)
        self.notice('لم يُسجّل جوابك؛ لا تستخدم علامتي « » أو رموز التحكم، ولا ترسل جوابًا فارغًا. أعد إرساله باستخدام «رد» على السؤال الأصلي.')

    def test_multiline_header_gets_exact_guidance(self):
        # A stored multiline key reaches the header validator through a real update.
        request = self.free_request()
        update = self.typed_update(request)
        data = self.bridge.load()
        data['questions'][request['id']]['key'] = 'header\n- ledger entry'
        self.bridge.save(data)
        self.transport.calls.clear()
        self.deliver(update)
        self.notice('لم يُسجّل جوابك؛ أعد إرساله في سطر واحد دون أسطر إضافية، باستخدام «رد» على السؤال الأصلي.')

    def test_reserved_header_token_gets_exact_guidance(self):
        # A stored reserved key is not produced by the normal question path,
        # so exercise the refusal mapping directly.
        request = self.free_request()
        update = self.typed_update(request)
        self.transport.calls.clear()
        self.bridge.notify_typed_refusal(update, 'reserved owner header token')
        self.notice('لم يُسجّل جوابك؛ يحتوي كلمة محجوزة للنظام. أعد صياغته ثم أرسله باستخدام «رد» على السؤال الأصلي.')

    def test_non_owner_sender_gets_no_notice(self):
        request = self.free_request()
        self.transport.calls.clear()
        update = self.typed_update(request)
        update['message']['from']['id'] = 999
        self.deliver(update)
        self.assertFalse(any(method == 'sendMessage' for method, _ in self.transport.calls))


if __name__ == '__main__':
    unittest.main()
