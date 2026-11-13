"""Offline Telegram approvals: only fake config, public seed, injected transport."""
import copy
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from plan_owner import Owner, CHAIN
from sup.tests.owner_fixture import write
import owner_telegram as tg


class FakeTransport:
    def __init__(self):
        self.calls = []
        self.updates = []
        self.failures = []

    def __call__(self, method, payload):
        self.calls.append((method, copy.deepcopy(payload)))
        if self.failures:
            raise self.failures.pop(0)
        if method == 'sendMessage':
            return {'message_id': 71, 'chat': {'id': 123}, 'text': payload['text']}
        if method == 'getUpdates':
            return self.updates
        return True


class Telegram(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        write(self.root)
        self.state = self.root/'state'
        self.config = self.root/'fake.env'
        self.config.write_text('TELEGRAM_BOT_TOKEN=FAKE_TOKEN\nTELEGRAM_CHAT_ID=123\n')
        self.config.chmod(0o600)
        self.transport = FakeTransport()
        generation = patch.object(tg.Bridge, 'release_generation', return_value='a'*64)
        self.generation = generation.start(); self.addCleanup(generation.stop)
        self.bridge = self.make()
        self.question = 'S1 approve?'

    def make(self):
        return tg.Bridge(self.state, self.root/'ledger', self.root/'chain.tsv', self.root/'plan.json',
                         self.config, transport=self.transport, sleep=lambda _: None)

    def owner(self):
        return Owner(json.loads((self.root/'plan.json').read_text()),
                     (self.root/'ledger').read_text, (self.root/'chain.tsv').read_text,
                     state=self.state)

    def request(self):
        return self.bridge.ask('S1', self.question)

    def update(self, request, n=10, answer='a'):
        return {'update_id': n, 'callback_query': {'id': 'cb'+str(n), 'from': {'id': 123},
                'data': 'ot:'+request['nonce']+':'+answer,
                'message': {'message_id': 71, 'chat': {'id': 123}, 'text': self.question}}}

    def deliver(self, update):
        self.transport.updates = [update]
        self.bridge.poll_once()

    def extra_blocks(self):
        return self.owner().blocks()[14:]

    def free_request(self):
        from agreement_inputs import question_key
        self.question = 'LR119-F0: what measurable acceptance or cited primary source establishes completion of objective "repair"?'
        return self.bridge.ask(question_key('LR119-F0', self.question), self.question)

    def typed_update(self, request, n=10, answer='  المصدر docs/acceptance.md، والنجاح 100%  ', mid=80, legacy=False, hinted=False):
        return dict(update_id=n, message=dict(message_id=mid, chat=dict(id=123),
            **{'from': dict(id=123)}, text=answer,
            reply_to_message=dict(message_id=request['message_id'], chat=dict(id=123),
                text=request['question']+('\n\n'+tg.TEXT_REPLY_HINT if hinted and not legacy else ''))))

    def test_each_question_type_has_deterministic_arabic_explanation_before_exact_canonical(self):
        from owner_continuation import question
        cases = [
            (question(tg.REPO, 1726, 10, 3, 'a'*64), ['PR #1726', 'نقطة التوقف 10', '3 جولات', '«اعتمد»', '«لا»']),
            ('Add to EXPECTED_FILES for Khalid9814/baloot-platform #1726: ["scripts/a.py", "scripts/b.py"]?',
             ['PR #1726', 'scripts/a.py', 'scripts/b.py', '«اعتمد»', '«لا»']),
            ('LR119-F0: what measurable acceptance or cited primary source establishes completion?',
             ['سؤال اتفاق للشريحة LR119-F0', 'معيار نجاح', 'مصدر', '«رد»', 'سطر واحد', 'حرفيًا']),
            ('Choose packet for LR119-F0: A (Codex) or B (Claude)?', ['LR119-F0', 'A', 'B', 'Codex', 'Claude']),
            ('Merge #1726 head=abcdef123456?', ['دمج PR #1726', 'abcdef123456', '«اعتمد»', '«لا»']),
            ('Approve plan scope for LR119-F0 EXPECTED_FILES: ["scripts/a.py"]?',
             ['نطاق الخطة', 'LR119-F0', 'scripts/a.py', '«اعتمد»', '«لا»']),
            ('LR119-F0 authorize action?', ['LR119-F0', '«اعتمد»', '«لا»']),
            ('Authorize an action?', ['طلب قرار', '«اعتمد»', '«لا»']),
            ('What is the acceptance criterion?', ['جوابًا نصيًا', '«رد»', 'حرفيًا']),
        ]
        for n, (canonical, expected) in enumerate(cases):
            with self.subTest(canonical=canonical):
                before = len(self.transport.calls)
                request = self.bridge.ask('arabic-'+str(n), canonical)
                calls = self.transport.calls[before:]
                self.assertEqual([m for m, _ in calls], ['sendMessage', 'sendMessage'])
                explanation, original = [p for _, p in calls]
                self.assertEqual(explanation['text'], tg.arabic_explanation(canonical))
                self.assertNotIn('reply_markup', explanation)
                for text in expected: self.assertIn(text, explanation['text'])
                self.assertEqual(original['text'].encode(), canonical.encode())
                self.assertEqual('reply_markup' in original, bool(tg.callback_answers(canonical)))
                self.assertEqual(request['question'], canonical)
                self.assertEqual(request['question_sha256'], hashlib.sha256(canonical.encode()).hexdigest())
                self.assertEqual(self.bridge.ask(request['key'], canonical), request)
                self.assertEqual(len(self.transport.calls), before+2)

    def test_explanation_is_not_authority_and_canonical_receipt_still_verifies(self):
        original = self.transport.__call__; sends = []
        def transport(method, payload):
            result = original(method, payload)
            if method == 'sendMessage':
                sends.append(payload)
                result['message_id'] = 69+len(sends)
            return result
        self.bridge.injected_transport = transport
        request = self.request()
        self.assertEqual(request['message_id'], 71)
        for n, mid, text in [(10, 70, sends[0]['text']), (11, 71, self.question+' ')]:
            update = self.update(request, n)
            update['callback_query']['message'].update(message_id=mid, text=text)
            self.deliver(update)
            self.assertEqual(self.extra_blocks(), [])
        self.deliver(self.update(request, 12))
        q = self.stored_question(request)
        block = self.owner().block(q['receipt']['reference'])
        self.assertIn('Question: «'+self.question+'» Answer verbatim: «اعتمد»', block)
        self.assertNotIn(sends[0]['text'], block)

    def test_explanation_or_canonical_delivery_uncertainty_blocks_resend(self):
        original = self.transport.__call__
        for fail_at in (1, 2):
            with self.subTest(fail_at=fail_at):
                sends = []
                def transport(method, payload):
                    sends.append(payload)
                    if len(sends) == fail_at: raise OSError('fixture uncertain send')
                    return original(method, payload)
                self.bridge.injected_transport = transport
                key = 'uncertain-'+str(fail_at)
                with self.assertRaises(tg.Refused): self.bridge.ask(key, self.question)
                self.assertEqual(len(sends), fail_at)
                self.bridge = self.make()
                with self.assertRaises(tg.Refused): self.bridge.ask(key, self.question)
                self.assertEqual(len(sends), fail_at)

    def test_long_scope_explanation_is_split_without_changing_question(self):
        path = 'x'*3800+'.py'
        canonical = f'Add to EXPECTED_FILES for {tg.REPO} #1726: '+json.dumps([path])+'?'
        self.bridge.ask('long-scope', canonical)
        messages = [p['text'] for m, p in self.transport.calls if m == 'sendMessage']
        self.assertGreater(len(messages), 2)
        self.assertEqual(''.join(messages[:-1]), tg.arabic_explanation(canonical))
        self.assertEqual(messages[-1], canonical)
        self.assertTrue(all(len(m.encode('utf-16-le'))//2 <= 4096 for m in messages))

    def test_both_question_sends_require_exact_response_identity_and_bytes(self):
        original = self.transport.__call__
        for fail_at in (1, 2):
            for field in ('text', 'chat'):
                with self.subTest(fail_at=fail_at, field=field):
                    sends = []
                    def transport(method, payload):
                        sends.append(payload)
                        result = original(method, payload)
                        if len(sends) == fail_at:
                            if field == 'text': result['text'] += ' '
                            else: result['chat']['id'] = 999
                        return result
                    self.bridge.injected_transport = transport
                    key = 'bad-response-'+str(fail_at)+field
                    with self.assertRaises(tg.Refused): self.bridge.ask(key, self.question)
                    self.assertEqual(len(sends), fail_at)
                    qid = hashlib.sha256(key.encode()).hexdigest()
                    self.assertEqual(self.bridge.load()['questions'][qid]['status'], 'uncertain')
                    with self.assertRaises(tg.Refused): self.bridge.ask(key, self.question)
                    self.assertEqual(len(sends), fail_at)

    def test_legacy_hinted_free_text_question_still_verifies(self):
        request = self.free_request()
        self.deliver(self.typed_update(request, hinted=True))
        q = self.stored_question(request)
        self.assertEqual(self.owner().block(q['receipt']['reference']), q['receipt']['block'])

    def test_result_messages_are_arabic_and_never_forward_raw_diagnostics(self):
        self.question = 'Continue repairs for Khalid9814/baloot-platform #1726 after checkpoint=10 for 3 additional rounds?'
        request = self.request()
        diagnostic = ('unhold.sh exit_code=3; stderr=SECRET_FIXTURE expected_revision='+('a'*64)+
                      '; received_revision='+('b'*64)+'; expected_generation='+('c'*64))
        for state, attempts, expected in [('applied', 1, 'تم تطبيق'), ('refused', 0, 'تم استلام الرفض'),
                ('failed', 1, 'تعذّر تطبيقه'), ('release-deferred', 1, 'سيُعاد التحقق'),
                ('release-deferred', 3, 'ثلاث محاولات')]:
            with self.subTest(state=state, attempts=attempts):
                q = dict(request, application=state, application_message=diagnostic,
                         release_error=diagnostic*100, release_attempts=attempts,
                         receipt=dict(line=2313), result_notification_pending=True,
                         pending=dict(update_id=10))
                self.bridge.notify_result(self.bridge.load(), q)
                text = self.transport.calls[-1][1]['text']
                self.assertIn(expected, text)
                self.assertIn('PR #1726', text)
                self.assertNotIn('SECRET_FIXTURE', text)
                self.assertNotIn('stderr', text)
                self.assertLess(len(text.encode('utf-16-le'))//2, 4096)
                if state in ('failed', 'release-deferred'):
                    self.assertIn('رمز الخروج: 3', text)
                    self.assertIn('النسخة المطلوبة: '+'a'*64, text)
                    self.assertIn('النسخة المستلمة: '+'b'*64, text)
                    self.assertIn('جيل الشيفرة المطلوب: '+'c'*64, text)
                    self.assertEqual(text.count('رمز الخروج'), 1)

    def test_typed_receipt_does_not_echo_potentially_secret_answer_to_owner(self):
        request = self.free_request()
        self.transport.calls.clear()
        self.deliver(self.typed_update(request, answer='SECRET_OWNER_ANSWER'))
        q = self.stored_question(request)
        self.assertIn('Answer verbatim: «SECRET_OWNER_ANSWER»', q['receipt']['block'])
        messages = [p['text'] for m, p in self.transport.calls if m in ('sendMessage', 'editMessageText')]
        self.assertIn('تم تسجيل جوابك.', messages)
        self.assertTrue(all('SECRET_OWNER_ANSWER' not in text for text in messages))

    def test_free_text_reply_records_verbatim_chained_receipt_consumed_by_agreement_inputs(self):
        from agreement_inputs import answered_inputs
        request = self.free_request()
        payload = self.transport.calls[1][1]
        self.assertNotIn('reply_markup', payload)
        self.assertEqual(payload['text'], self.question)
        self.assertIn('سؤال اتفاق للشريحة LR119-F0', self.transport.calls[0][1]['text'])
        update = self.typed_update(request)
        raw = json.dumps(update, ensure_ascii=True, indent=2).encode()
        update = tg.RawUpdate(update, raw)
        original_record = tg.record
        def recording(*args, **kwargs):
            self.assertFalse(any(p.get('text') == 'تم تسجيل جوابك.' for _, p in self.transport.calls))
            return original_record(*args, **kwargs)
        with patch.object(tg, 'record', side_effect=recording), \
                patch.object(tg, 'APPLIERS', ((lambda _: dict(pr=1726), 'apply_scope'),)), \
                patch.object(self.bridge, 'apply_scope') as scope, \
                patch.object(self.bridge, 'apply_continue') as continuation:
            self.deliver(update)
        scope.assert_not_called(); continuation.assert_not_called()
        q = self.stored_question(request)
        self.assertEqual(q['status'], 'answered')
        self.assertEqual(q['application'], 'recorded-only')
        self.assertTrue(q['checkpoint_recorded'])
        block = self.owner().block(q['receipt']['reference'])
        self.assertIn('Question: «'+request['question']+'» Answer verbatim: «'+update['message']['text']+'»', block)
        self.assertIn('TELEGRAM update_id=10 message_id=71 from=123', block)
        self.assertEqual((self.state/'owner-telegram/10.json').read_bytes(), raw)
        self.assertEqual((self.state/'owner-telegram/10.json').stat().st_mode & 0o777, 0o600)
        result = answered_inputs('LR119-F0', dict(open_questions=[self.question], owner_instructions=[]), self.owner())
        self.assertEqual(result['open_questions'], [])
        self.assertEqual(result['owner_instructions'], [dict(source=q['receipt']['reference'], verbatim=block)])
        wrong = answered_inputs('LR119-F1', dict(open_questions=[self.question], owner_instructions=[]), self.owner())
        self.assertEqual(wrong['open_questions'], [self.question])
        self.assertTrue(any(m == 'sendMessage' and p['text'] == 'تم تسجيل جوابك.' for m, p in self.transport.calls))
        self.assertFalse(any(m == 'answerCallbackQuery' for m, _ in self.transport.calls))

    def test_preupgrade_free_text_question_with_buttons_accepts_typed_reply_without_resending(self):
        request = self.free_request()
        # Model the old outbox: canonical question, sent status and message id;
        # no delivery-kind metadata or hint was persisted by the old service.
        self.transport.calls.clear()
        self.bridge = self.make()
        self.assertEqual(self.bridge.ask(request['key'], request['question']), request)
        self.assertEqual(self.transport.calls, [])
        self.deliver(self.typed_update(request, legacy=True))
        q = self.stored_question(request)
        self.assertEqual(self.owner().block(q['receipt']['reference']), q['receipt']['block'])

    def test_typed_reply_validation_refuses_spoofs_empty_oversize_and_unsafe_text(self):
        request = self.free_request()
        bad = []
        for field in ('reply', 'user', 'chat', 'reply-chat', 'reply-id', 'question', 'message-id', 'old-message'):
            update = self.typed_update(request); message = update['message']
            if field == 'reply': message.pop('reply_to_message')
            elif field == 'user': message['from']['id'] = 999
            elif field == 'chat': message['chat']['id'] = 999
            elif field == 'reply-chat': message['reply_to_message']['chat']['id'] = 999
            elif field == 'reply-id': message['reply_to_message']['message_id'] = 72
            elif field == 'question': message['reply_to_message']['text'] += ' '
            elif field == 'message-id': message['message_id'] = True
            elif field == 'old-message': message['message_id'] = 70
            bad.append((field, update))
        for text in ('', '   ', None, 'x'*2001, '😀'*1001, 'forged «answer»', 'first\n- forged entry', 'nul\x00'):
            bad.append((repr(text)[:30], self.typed_update(request, answer=text)))
        for n, (case, update) in enumerate(bad, 10):
            with self.subTest(case=case):
                update['update_id'] = n
                self.deliver(update)
                self.assertEqual(self.extra_blocks(), [])
                self.assertEqual(self.stored_question(request)['status'], 'sent')
        self.assertFalse((self.state/'owner-telegram').exists())
        for n, status in enumerate(('sending', 'uncertain', 'answered'), 100):
            data = self.bridge.load(); data['questions'][request['id']]['status'] = status
            self.bridge.save(data)
            self.deliver(self.typed_update(request, n=n))
            self.assertEqual(self.extra_blocks(), [])

    def test_free_text_questions_refuse_old_approve_buttons(self):
        request = self.free_request()
        self.deliver(self.update(request))
        self.assertEqual(self.extra_blocks(), [])
        self.deliver(self.typed_update(request, n=11, legacy=True))
        self.assertEqual(len(self.extra_blocks()), 1)

    def test_typed_refusal_audits_exact_static_reason_without_message_text(self):
        request = self.free_request()
        cases = [('not-a-reply', lambda m: m.pop('reply_to_message')),
                 ('reply-question', lambda m: m['reply_to_message'].update(message_id=72)),
                 ('message-id', lambda m: m.update(message_id=True)),
                 ('reply-message-id', lambda m: m['reply_to_message'].update(message_id=False)),
                 ('message-before-question', lambda m: m.update(message_id=70)),
                 ('question-bytes', lambda m: m['reply_to_message'].update(text='PRIVATE_QUESTION')),
                 ('missing-field:text', lambda m: m.pop('text')),
                 ('typed answer too long', lambda m: m.update(text='PRIVATE_ANSWER'*200)),
                 ('Telegram owner fields must be single lines', lambda m: m.update(text='PRIVATE_ANSWER\nsecond line'))]
        for uid, (reason, mutate) in enumerate(cases, 10):
            with self.subTest(reason=reason):
                update = self.typed_update(request, n=uid, answer='PRIVATE_ANSWER')
                mutate(update['message']); self.deliver(update)
                rows = [json.loads(s) for s in (self.state/'owner-telegram.audit.jsonl').read_text().splitlines()]
                refusal = next(r for r in rows if r.get('event') == 'refused' and r.get('update_id') == uid)
                self.assertEqual(refusal['validation_reason'], reason)
                self.assertEqual(self.stored_question(request)['status'], 'sent')
        audit = (self.state/'owner-telegram.audit.jsonl').read_text()
        self.assertNotIn('PRIVATE_', audit)
        self.assertFalse((self.state/'owner-telegram').exists())
        self.assertEqual(self.extra_blocks(), [])

    def test_refused_text_gets_arabic_pilot_guidance_and_corrected_resend_is_accepted(self):
        request = self.free_request()
        update = self.typed_update(request)
        update['message'].pop('reply_to_message')
        self.deliver(update)
        notices = [p['text'] for m, p in self.transport.calls if m == 'sendMessage']
        self.assertIn('لم يُسجّل جوابك؛ استخدم «رد» على رسالة السؤال الأصلي الذي لم تُجب عنه، ثم أعد إرسال جوابك في سطر واحد.', notices)
        self.bridge = self.make()
        # A refusal reserves neither the question nor the typed message id.
        self.deliver(self.typed_update(request, n=11, mid=81))
        self.assertEqual(len(self.extra_blocks()), 1)
        self.deliver(self.typed_update(request, n=12, mid=82))
        rows = [json.loads(s) for s in (self.state/'owner-telegram.audit.jsonl').read_text().splitlines()]
        self.assertEqual(next(r for r in rows if r.get('update_id') == 12 and r['event'] == 'refused')['validation_reason'],
                         'already-answered')
        self.assertEqual(len(self.extra_blocks()), 1)

    def test_typed_refusal_does_not_notify_untrusted_sender(self):
        request = self.free_request(); self.transport.calls.clear()
        update = self.typed_update(request); update['message'].pop('reply_to_message')
        update['message']['from']['id'] = 999
        self.deliver(update)
        self.assertFalse(any(m == 'sendMessage' for m, _ in self.transport.calls))

    def test_typed_reply_refuses_authority_and_packet_choice_questions(self):
        from owner_continuation import question
        questions = [self.question,
            'Add to EXPECTED_FILES for Khalid9814/baloot-platform #1726: ["scripts/a.py"]?',
            question(tg.REPO, 1726, 10, 3),
            'Approve plan scope for S1 EXPECTED_FILES: ["scripts/a.py"]?',
            'Choose packet for S1: A (Codex) or B (Claude)?']
        with patch.object(self.bridge, 'apply_scope') as scope, patch.object(self.bridge, 'apply_continue') as continuation:
            for n, text in enumerate(questions, 10):
                with self.subTest(question=text):
                    request = self.bridge.ask('authority '+str(n), text)
                    # Avoid ambiguous message ids from the simple fake transport.
                    data = self.bridge.load()
                    data['questions'] = {request['id']: data['questions'][request['id']]}
                    self.bridge.save(data)
                    self.deliver(self.typed_update(request, n=n, answer='اعتمد', legacy=True))
                    self.assertEqual(self.extra_blocks(), [])
        scope.assert_not_called(); continuation.assert_not_called()

    def test_typed_reply_update_and_message_replays_refused_after_restart(self):
        request = self.free_request(); update = self.typed_update(request)
        self.deliver(update)
        self.bridge = self.make()
        self.deliver(update)
        self.deliver(self.typed_update(request, n=11, mid=81))
        self.assertEqual(len(self.extra_blocks()), 1)
        other = self.bridge.ask('different free question', 'What primary source establishes the other objective?')
        data = self.bridge.load(); data['questions'][other['id']]['message_id'] = 72; self.bridge.save(data)
        other['message_id'] = 72
        # Same typed message id with a new update id and a different valid reply.
        self.deliver(self.typed_update(other, n=12, mid=80))
        self.assertEqual(self.stored_question(other)['status'], 'sent')
        self.assertEqual(len(self.extra_blocks()), 1)
        self.deliver(self.typed_update(other, n=13, mid=82))
        self.assertEqual(len(self.extra_blocks()), 2)

    def test_typed_reply_recovers_recording_without_duplicate_ledger_append(self):
        request = self.free_request(); original = tg.record
        def crash_after_record(*args, **kwargs):
            original(*args, **kwargs)
            raise OSError('fixture crash after durable append')
        with patch.object(tg, 'record', side_effect=crash_after_record):
            with self.assertRaises(OSError): self.deliver(self.typed_update(request))
        self.assertEqual(self.stored_question(request)['status'], 'recording')
        self.bridge = self.make()
        self.deliver(self.typed_update(request))
        self.assertEqual(len(self.extra_blocks()), 1)
        q = self.stored_question(request)
        self.assertEqual(self.owner().block(q['receipt']['reference']), q['receipt']['block'])

    def test_typed_receipt_ack_retries_after_record_without_duplicate_answer(self):
        request = self.free_request(); transport = self.transport.__call__
        def failed_ack(method, payload):
            if method == 'sendMessage' and payload.get('text') == 'تم تسجيل جوابك.':
                self.assertEqual(len(self.extra_blocks()), 1)
                raise tg.HTTPFailure(400)
            return transport(method, payload)
        self.bridge.injected_transport = failed_ack
        self.deliver(self.typed_update(request))
        self.assertTrue(self.stored_question(request)['text_ack_pending'])
        self.bridge = self.make(); self.transport.updates = []
        self.bridge.poll_once()
        self.assertFalse(self.stored_question(request)['text_ack_pending'])
        self.assertEqual(len(self.extra_blocks()), 1)

    def test_typed_receipt_verifier_checks_reply_identity_question_and_answer(self):
        from owner_channel import require
        request = self.free_request(); update = self.typed_update(request)
        self.deliver(update)
        block = self.stored_question(request)['receipt']['block']
        original_digest = hashlib.sha256((self.state/'owner-telegram/10.json').read_bytes()).hexdigest()
        for field in ('user', 'chat', 'reply-id', 'question', 'answer', 'empty', 'oversize', 'message-id', 'authority'):
            with self.subTest(field=field):
                forged = copy.deepcopy(update); message = forged['message']; candidate = block
                if field == 'user': message['from']['id'] = 999
                elif field == 'chat': message['chat']['id'] = 999
                elif field == 'reply-id': message['reply_to_message']['message_id'] = 72
                elif field == 'question': message['reply_to_message']['text'] += ' '
                elif field == 'answer': message['text'] += ' '
                elif field == 'empty': message['text'] = ' '
                elif field == 'oversize': message['text'] = 'x'*2001
                elif field == 'message-id': message['message_id'] = 70
                elif field == 'authority':
                    text = 'S1 approve?'
                    message['reply_to_message']['text'] = text
                    candidate = candidate.replace(request['question'], text).replace(request['question_sha256'], hashlib.sha256(text.encode()).hexdigest())
                raw = json.dumps(forged, ensure_ascii=False).encode()
                (self.state/'owner-telegram/10.json').write_bytes(raw)
                candidate = candidate.replace(original_digest, hashlib.sha256(raw).hexdigest())
                with self.assertRaises(ValueError): require(candidate, [], self.state)

    def test_packet_choice_buttons_record_verified_selection(self):
        self.question = 'Choose packet for S1: A (Codex) or B (Claude)?'
        request = self.bridge.ask('PACKET-SELECTION S1 sha256='+'a'*64, self.question)
        keyboard = self.transport.calls[1][1]['reply_markup']['inline_keyboard'][0]
        self.assertEqual([b['text'] for b in keyboard], ['A (Codex)', 'B (Claude)'])
        self.deliver(self.update(request, answer='B'))
        span, block = self.extra_blocks()[0]
        self.assertIn('Answer verbatim: «B»', block)
        ref = 'ledger:'+CHAIN.OWNER.match(block)[1]+'#L'+span.split('-')[0]
        self.assertEqual(self.owner().block(ref), block)

    def test_packet_choice_rejects_approval_callback_and_normal_question_rejects_choice(self):
        self.question = 'Choose packet for S1: A (Codex) or B (Claude)?'
        request = self.request()
        self.deliver(self.update(request, answer='a'))
        self.assertEqual(self.extra_blocks(), [])
        self.question = 'S2 approve?'
        request = self.bridge.ask('S2', self.question)
        self.deliver(self.update(request, n=11, answer='B'))
        self.assertEqual(self.extra_blocks(), [])

    def scope_request(self, paths=None):
        self.question = 'Add to EXPECTED_FILES for Khalid9814/baloot-platform #1726: '+json.dumps(sorted(paths or ['scripts/a.py']))+'?'
        (self.state/'ESCALATE-1726').write_text('1726 SCOPE_UPDATE_REQUIRED scripts/a.py\n')
        # A deliberately unrelated key proves dispatch depends on question bytes.
        return self.bridge.ask('unrelated immutable key', self.question)

    def stored_question(self, request):
        return json.loads(self.bridge.store.read_text())['questions'][request['id']]

    def test_scope_applies_through_real_prep_verifier_before_unhold(self):
        request = self.scope_request(['scripts/b.py', 'scripts/a.py'])
        def release(pr, binding):
            self.assertEqual(pr, 1726)
            self.assertEqual(binding['operation'], 'scope')
            record = json.loads((self.state/'owner-scope-1726').read_text())
            self.assertEqual(record, dict(operation='scope', pr=1726, repo=tg.REPO,
                paths=['scripts/a.py', 'scripts/b.py'], evidence_url=self.stored_question(request)['receipt']['reference']))
            self.assertTrue((self.state/'ESCALATE-1726').is_file())
            self.assertFalse((self.state/'ESCALATE-1726.handled-telegram-10').exists())
            from pr_lifecycle import release_record
            self.assertEqual(release_record(self.state, 1726)['phase'], 'prepared')
            receipts = list((self.state/'owner-grants').glob('scope-1726-*.json'))
            self.assertEqual(len(receipts), 1)  # created only by prep's real Python
            self.assertEqual(json.loads(receipts[0].read_text()), record)
            checkpoint = json.loads((self.root/'chain.tsv.checkpoint.json').read_text())
            self.assertEqual(checkpoint['head'], CHAIN.decode((self.root/'chain.tsv').read_text())[-1][3])
            self.assertEqual(checkpoint['echo_reference'], 'telegram message_id=71')
        with patch.object(self.bridge, 'unhold', side_effect=release) as unhold:
            self.deliver(self.update(request))
        self.assertEqual(unhold.call_count, 1)
        self.assertEqual(unhold.call_args.args[0], 1726)
        self.assertEqual(unhold.call_args.args[1]['operation'], 'scope')
        self.assertEqual(self.stored_question(request)['application'], 'applied')
        events = [json.loads(line)['event'] for line in (self.state/'owner-telegram.audit.jsonl').read_text().splitlines()]
        self.assertLess(events.index('recorded'), events.index('checkpoint-recorded'))
        self.assertLess(events.index('checkpoint-recorded'), events.index('scope-verified'))
        self.assertLess(events.index('scope-verified'), events.index('scope-applied'))
        self.assertTrue(any('تم تطبيق' in p['text'] for m, p in self.transport.calls if m == 'sendMessage'))

    def test_scope_refusal_records_no_grant_or_release_and_tells_owner(self):
        request = self.scope_request()
        with patch.object(self.bridge, 'verify_scope') as verify, patch.object(self.bridge, 'unhold') as unhold:
            self.deliver(self.update(request, answer='r'))
        verify.assert_not_called(); unhold.assert_not_called()
        self.assertFalse((self.state/'owner-scope-1726').exists())
        self.assertTrue((self.state/'ESCALATE-1726').is_file())
        self.assertIn('Answer verbatim: «لا»', self.extra_blocks()[0][1])
        self.assertTrue(any('لم يُطبّق' in p['text'] for m, p in self.transport.calls if m == 'sendMessage'))

    def test_scope_duplicate_update_and_restart_do_not_reapply(self):
        request = self.scope_request(); update = self.update(request)
        with patch.object(tg.Bridge, 'unhold') as unhold:
            self.deliver(update)
            grant = (self.state/'owner-scope-1726').stat().st_mtime_ns
            sends = sum(m == 'sendMessage' for m, _ in self.transport.calls)
            self.bridge = self.make()
            self.deliver(update); self.deliver(self.update(request, 11))
        self.assertEqual(unhold.call_count, 1)
        self.assertEqual(unhold.call_args.args[0], 1726)
        self.assertEqual(unhold.call_args.args[1]['operation'], 'scope')
        self.assertEqual((self.state/'owner-scope-1726').stat().st_mtime_ns, grant)
        self.assertEqual(sum(m == 'sendMessage' for m, _ in self.transport.calls), sends)
        self.assertEqual(len(self.extra_blocks()), 1)

    def test_scope_real_verification_failure_keeps_hold_logs_exact_reason_and_tells_owner(self):
        request = self.scope_request(['../secret'])
        reason = 'owner action refused: exact canonical repository-relative scope paths required'
        with patch.object(self.bridge, 'unhold') as unhold:
            self.deliver(self.update(request))
            self.transport.updates = []; self.bridge.poll_once()
        unhold.assert_not_called()
        self.assertTrue((self.state/'ESCALATE-1726').is_file())
        self.assertFalse(list(self.state.glob('ESCALATE-1726.handled-*')))
        self.assertFalse((self.state/'owner-grants').exists())
        self.assertFalse((self.state/'owner-scope-1726').exists())
        self.assertEqual(self.stored_question(request)['application'], 'failed')
        self.assertIn(reason, (self.root/'baloot-log.txt').read_text())
        audit = [json.loads(line) for line in (self.state/'owner-telegram.audit.jsonl').read_text().splitlines()]
        self.assertEqual([r['reason'] for r in audit if r['event'] == 'application-failed'], [reason])
        self.assertTrue(any(p['text'] == tg.result_message(self.stored_question(request)) and 'تعذّر تطبيقه' in p['text']
                            for m, p in self.transport.calls if m == 'sendMessage'))
        self.assertFalse(any(reason in p.get('text', '') for _, p in self.transport.calls))

    def test_scope_verification_failure_restores_previous_grant(self):
        request = self.scope_request()
        marker = self.state/'owner-scope-1726'; previous = b'{"previous":"grant"}'
        marker.write_bytes(previous)
        with patch.object(self.bridge, 'verify_scope', side_effect=tg.Refused('fixture verify refused')), \
             patch.object(self.bridge, 'unhold') as release:
            self.deliver(self.update(request))
        release.assert_not_called()
        self.assertEqual(marker.read_bytes(), previous)
        self.assertTrue((self.state/'ESCALATE-1726').is_file())

    def test_checkpoint_requires_successful_echo_then_retries_without_second_answer(self):
        request = self.scope_request()
        previous = (self.root/'chain.tsv.checkpoint.json').read_bytes()
        original = self.transport.__call__
        def fail_echo(method, payload):
            if method == 'sendMessage' and payload['text'].startswith('سطر السجل '):
                raise tg.HTTPFailure(400)
            return original(method, payload)
        self.bridge.injected_transport = fail_echo
        with patch.object(tg.Bridge, 'unhold') as unhold:
            self.deliver(self.update(request))
            self.assertEqual((self.root/'chain.tsv.checkpoint.json').read_bytes(), previous)
            self.assertTrue(self.stored_question(request)['completion_pending'])
            self.assertFalse((self.state/'owner-scope-1726').exists())
            self.assertTrue((self.state/'ESCALATE-1726').exists())
            unhold.assert_not_called()
            self.assertIn('checkpoint-failed', (self.root/'baloot-log.txt').read_text())
            self.bridge = self.make(); self.transport.updates = []; self.bridge.poll_once()
        self.assertEqual(unhold.call_count, 1)
        self.assertEqual(unhold.call_args.args[0], 1726)
        self.assertEqual(unhold.call_args.args[1]['operation'], 'scope')
        self.assertEqual(len(self.extra_blocks()), 1)
        echo = self.stored_question(request)['echo']
        self.assertEqual(echo['blocks'], 15)
        head = CHAIN.decode((self.root/'chain.tsv').read_text())[-1][3]
        self.assertEqual(echo['head'], head)
        self.assertTrue(any(p['text'] == f"سطر السجل {self.stored_question(request)['receipt']['line']}\nعدد الكتل 15\nبصمة السلسلة {head}"
                            for m, p in self.transport.calls if m == 'sendMessage'))

    def test_echo_success_checkpoint_failure_reuses_completed_send(self):
        request = self.request()
        with patch.object(self.bridge, 'command', side_effect=tg.Refused('fixture checkpoint failure')):
            self.deliver(self.update(request))
        self.assertNotIn('checkpoint_recorded', self.stored_question(request))
        echo_sends = sum(m == 'sendMessage' for m, _ in self.transport.calls)
        self.bridge = self.make(); self.transport.updates = []; self.bridge.poll_once()
        self.assertTrue(self.stored_question(request)['checkpoint_recorded'])
        self.assertEqual(sum(m == 'sendMessage' for m, _ in self.transport.calls), echo_sends)

    def test_noncanonical_scope_and_other_forms_are_recorded_only(self):
        questions = [
            'Add to EXPECTED_FILES for Khalid9814/baloot-platform #1726: ["scripts/b.py", "scripts/a.py"]?',
            'Add to EXPECTED_FILES for Khalid9814/baloot-platform #1726:  ["scripts/a.py"]?',
            'Add to EXPECTED_FILES for Khalid9814/baloot-platform #01726: ["scripts/a.py"]?',
            'Add to EXPECTED_FILES for other/repo #1726: ["scripts/a.py"]?',
            'Approve queue scope for S1 EXPECTED_FILES: ["scripts/a.py"]?',
            'Approve plan scope for S1 EXPECTED_FILES: ["scripts/a.py"]?',
            'Continue repairs for Khalid9814/baloot-platform #1726 after checkpoint=5 for 2 additional rounds?',
        ]
        with patch.object(self.bridge, 'verify_scope') as verify, patch.object(self.bridge, 'unhold') as unhold:
            for n, question in enumerate(questions, 20):
                self.question = question
                request = self.bridge.ask('SCOPE-1726 '+str(n), question)
                self.deliver(self.update(request, n))
                self.assertEqual(self.stored_question(request)['application'],
                                 'failed' if question.startswith('Continue repairs for ') else 'recorded-only')
        verify.assert_not_called(); unhold.assert_not_called()
        self.assertFalse((self.state/'owner-scope-1726').exists())
        self.assertEqual(len(self.extra_blocks()), len(questions))

    def test_interrupted_release_is_not_replayed(self):
        request = self.scope_request()
        # Simulate process death after durable release intent and before result.
        def interrupted(*args):
            from pr_lifecycle import release_record, save_release
            journal = release_record(self.state, 1726); journal['phase'] = 'mutating'
            save_release(self.state, 1726, journal)
            raise KeyboardInterrupt
        with patch.object(self.bridge, 'unhold', side_effect=interrupted):
            with self.assertRaises(KeyboardInterrupt): self.deliver(self.update(request))
        self.assertEqual(self.stored_question(request)['application'], 'releasing')
        self.bridge = self.make()
        with patch.object(self.bridge, 'unhold') as unhold, patch.object(self.bridge, 'command', return_value='{"labels":[]}') as view:
            self.deliver(self.update(request))
        unhold.assert_not_called(); view.assert_called_once()
        self.assertEqual(self.stored_question(request)['application'], 'release-unconfirmed')
        self.assertEqual(len(self.extra_blocks()), 1)
        self.assertTrue((self.state/'ESCALATE-1726').is_file())

    def test_unhold_command_has_exact_fixed_destination(self):
        with patch.object(self.bridge, 'command') as command:
            self.bridge.unhold(1726)
        command.assert_called_once_with(['bash', str(SUP/'unhold.sh'), '1726', 'needs-fix'], timeout=240)

    def test_unhold_passes_consumed_grant_binding_to_final_release_guard(self):
        binding = dict(grant='a'*64, epoch=1, handled='ESCALATE-1726.handled-telegram-10', escalation_sha256='b'*64)
        with patch.object(self.bridge, 'command') as command: self.bridge.unhold(1726, binding)
        command.assert_called_once_with(['bash', str(SUP/'unhold.sh'), '1726', 'needs-fix',
                                        'a'*64, '1', binding['handled'], 'b'*64], timeout=240)

    def test_only_unhold_pre_mutation_exit_3_is_a_retryable_deferral(self):
        import subprocess
        args = ['bash', str(SUP/'unhold.sh'), '1726', 'needs-fix']
        for code, error in ((3, tg.ReleaseDeferred), (1, tg.Refused)):
            with patch.object(tg.subprocess, 'run', return_value=subprocess.CompletedProcess(args, code, '', 'fixture failure')):
                with self.assertRaises(error) as raised: self.bridge.command(args)
            if code == 1: self.assertNotIsInstance(raised.exception, tg.ReleaseDeferred)

    def test_unhold_records_exact_exit_and_stderr_in_audit_and_exception(self):
        import subprocess
        args = ['bash', str(SUP/'unhold.sh'), '1726', 'needs-fix']
        for code, stderr in ((3, ''), (3, 'exact revision mismatch\nsecond line\n'),
                             (1, 'GitHub outcome uncertain\n'), (0, 'diagnostic\n')):
            with self.subTest(code=code, stderr=stderr), patch.object(tg.subprocess, 'run',
                    return_value=subprocess.CompletedProcess(args, code, '', stderr)):
                if code:
                    with self.assertRaises(tg.Refused) as raised: self.bridge.command(args)
                    self.assertIn(f'exit_code={code}', str(raised.exception))
                    self.assertIn(stderr or '<empty>', str(raised.exception))
                else: self.bridge.command(args)
            row = json.loads((self.state/'owner-telegram.audit.jsonl').read_text().splitlines()[-1])
            self.assertEqual(row, dict(event='unhold-result', pr=1726, exit_code=code, stderr=stderr))

    def test_happy_path_one_block_archive_offset_and_receipt(self):
        request = self.request()
        self.assertEqual(request['question_sha256'], hashlib.sha256(self.question.encode()).hexdigest())
        keyboard = self.transport.calls[1][1]['reply_markup']['inline_keyboard'][0]
        self.assertEqual([b['text'] for b in keyboard], ['اعتمد', 'لا'])
        self.assertTrue(all(len(b['callback_data'].encode()) <= 64 and self.question not in b['callback_data'] for b in keyboard))
        update = self.update(request)
        self.deliver(update)
        blocks = self.extra_blocks()
        self.assertEqual(len(blocks), 1)
        span, block = blocks[0]
        ref = 'ledger:'+CHAIN.OWNER.match(block)[1]+'#L'+span.split('-')[0]
        self.assertEqual(self.owner().approved('S1', {'evidence_url': ref})['answer'], 'اعتمد')
        raw = (self.state/'owner-telegram/10.json').read_bytes()
        self.assertEqual(json.loads(raw), update)
        self.assertIn('raw_sha256='+hashlib.sha256(raw).hexdigest(), block)
        self.assertIn('TELEGRAM update_id=10 message_id=71 from=123', block)
        self.assertEqual((self.state/'owner-telegram/10.json').stat().st_mode & 0o777, 0o600)
        self.assertEqual(json.loads((self.state/'owner-telegram-state.json').read_text())['offset'], 11)
        methods = [m for m, _ in self.transport.calls]
        self.assertEqual(methods.count('answerCallbackQuery'), 1)
        self.assertLess(methods.index('answerCallbackQuery'), methods.index('sendMessage', 3))
        self.assertEqual(methods[-1], 'editMessageText')
        self.assertIn('سُجّل: اعتمد', self.transport.calls[-1][1]['text'])
        self.assertIn(span.split('-')[0], self.transport.calls[-1][1]['text'])

    def test_refusal_is_verbatim_and_not_approval(self):
        request = self.request(); self.deliver(self.update(request, answer='r'))
        span, block = self.extra_blocks()[0]
        self.assertIn('Answer verbatim: «لا»', block)
        with self.assertRaises(ValueError):
            self.owner().approved('S1', {'evidence_url': 'ledger:'+CHAIN.OWNER.match(block)[1]+'#L'+span.split('-')[0]})

    def test_spoofs_wrong_chat_nonce_message_free_text_refused(self):
        request = self.request()
        updates = []
        for field, value in [('from', 999), ('chat', 999), ('message', 72), ('nonce', 'wrong')]:
            u = self.update(request, 20+len(updates)); c = u['callback_query']
            if field == 'from': c['from']['id'] = value
            elif field == 'chat': c['message']['chat']['id'] = value
            elif field == 'message': c['message']['message_id'] = value
            else: c['data'] = 'ot:'+value+':a'
            updates.append(u)
        updates.append({'update_id': 30, 'message': {'from': {'id': 123}, 'chat': {'id': 123}, 'text': 'اعتمد'}})
        for u in updates: self.deliver(u)
        self.assertEqual(self.extra_blocks(), [])
        audit = (self.state/'owner-telegram.audit.jsonl').read_text()
        self.assertEqual(audit.count('"event": "refused"'), 5)
        self.assertNotIn('FAKE_TOKEN', audit)

    def test_replay_and_double_answer_even_after_restart(self):
        r = self.request(); u = self.update(r); self.deliver(u)
        self.bridge = self.make()
        self.deliver(u); self.deliver(self.update(r, 11, 'r'))
        self.assertEqual(len(self.extra_blocks()), 1)
        self.assertIn('refused', (self.state/'owner-telegram.audit.jsonl').read_text())

    def test_edited_question_bytes_and_callback_message_refused(self):
        r = self.request()
        u = self.update(r); u['callback_query']['message']['text'] += ' '
        self.deliver(u)
        statefile = self.state/'owner-telegram-state.json'
        data = json.loads(statefile.read_text())
        data['questions'][r['id']]['question'] += ' '
        statefile.write_text(json.dumps(data))
        self.deliver(self.update(r, 11))
        self.assertEqual(self.extra_blocks(), [])

    def test_missing_bad_permission_and_wrong_owner_config_fail_closed(self):
        self.config.unlink()
        with self.assertRaises(tg.Refused): self.request()
        self.assertEqual(self.transport.calls, [])
        self.config.write_text('TELEGRAM_BOT_TOKEN=FAKE_TOKEN\nTELEGRAM_CHAT_ID=123\n')
        self.config.chmod(0o644)
        with self.assertRaises(tg.Refused): self.request()
        self.config.chmod(0o600)
        with patch.object(tg.os, 'getuid', return_value=os.getuid()+1):
            with self.assertRaises(tg.Refused): self.request()
        self.assertEqual(self.transport.calls, [])

    def test_delivery_idempotent_key_bytes_pinned_and_transient_only_retry(self):
        self.transport.failures = [tg.HTTPFailure(500), tg.HTTPFailure(429)]
        r = self.request()
        self.assertEqual(self.request(), r)
        self.bridge = self.make(); self.assertEqual(self.request(), r)
        self.assertEqual([m for m, _ in self.transport.calls].count('sendMessage'), 4)
        with self.assertRaises(tg.Refused): self.bridge.ask('S1', self.question+' ')

    def test_retry_after_respected_and_transient_exhaustion_is_bounded(self):
        sleeps = []; self.bridge.sleep = sleeps.append
        self.transport.failures = [tg.HTTPFailure(429, 65)]
        self.request()
        self.assertEqual(sum(sleeps), 65)
        self.transport.failures = [tg.HTTPFailure(503)]*4
        before = len(self.transport.calls)
        with self.assertRaises(tg.Refused): self.bridge.ask('S2', 'S2 approve?')
        self.assertEqual(len(self.transport.calls)-before, 4)
        with self.assertRaises(tg.Refused): self.bridge.ask('S2', 'S2 approve?')
        self.assertEqual(len(self.transport.calls)-before, 4)

    def test_permanent_and_ambiguous_failure_never_automatically_resend(self):
        for failure in [tg.HTTPFailure(400), OSError('fake timeout URL with token FAKE_TOKEN')]:
            with self.subTest(failure=type(failure).__name__):
                self.transport.failures = [failure]
                with self.assertRaises(tg.Refused): self.bridge.ask(str(type(failure)), self.question)
                count = len(self.transport.calls)
                with self.assertRaises(tg.Refused): self.bridge.ask(str(type(failure)), self.question)
                self.assertEqual(len(self.transport.calls), count)
        self.assertNotIn('FAKE_TOKEN', (self.state/'owner-telegram.audit.jsonl').read_text())

    def test_mode_grandfathers_old_but_rejects_new_manual_block(self):
        tg.set_mode(self.state, 'telegram-only', self.owner())
        old = self.owner().blocks()[0]
        ref = 'ledger:'+CHAIN.OWNER.match(old[1])[1]+'#L'+old[0].split('-')[0]
        self.assertEqual(self.owner().block(ref), old[1])
        from owner_record import record
        receipt = record(self.root/'ledger', self.root/'chain.tsv', self.root/'plan.json', 'S1', self.question, 'اعتمد')
        with self.assertRaisesRegex(ValueError, 'TELEGRAM'):
            self.owner().block(receipt['reference'])
        self.request(); self.deliver(self.update(self.request()))
        self.assertEqual(len(self.extra_blocks()), 2)
        span, block = self.extra_blocks()[-1]
        self.owner().block('ledger:'+CHAIN.OWNER.match(block)[1]+'#L'+span.split('-')[0])

    def test_archive_tamper_and_missing_refused_by_owner(self):
        self.deliver(self.update(self.request()))
        span, block = self.extra_blocks()[0]
        ref = 'ledger:'+CHAIN.OWNER.match(block)[1]+'#L'+span.split('-')[0]
        archive = self.state/'owner-telegram/10.json'
        archive.write_text('{}')
        with self.assertRaises(ValueError): self.owner().block(ref)
        archive.unlink()
        with self.assertRaises((OSError, ValueError)): self.owner().block(ref)

    def test_archive_collision_never_overwritten(self):
        r = self.request()
        archive = self.state/'owner-telegram/10.json'; archive.parent.mkdir(exist_ok=True)
        archive.write_text('ORIGINAL'); archive.chmod(0o600)
        with self.assertRaises((ValueError, tg.Refused)): self.deliver(self.update(r))
        self.assertEqual(archive.read_text(), 'ORIGINAL')
        self.assertEqual(self.extra_blocks(), [])

    def test_merge_parser_accepts_channel_and_mode_enforces_it(self):
        import subprocess
        head = 'a'*40
        r = self.bridge.ask('MERGE-APPROVAL pr=#7 head='+head, 'Merge #7 head='+head[:12]+'?')
        self.question = r['question']; self.deliver(self.update(r))
        span, block = self.extra_blocks()[0]
        env = dict(os.environ, LEDGER=str(self.root/'ledger'), OWNER_CHAIN=str(self.root/'chain.tsv'),
                   OWNER_CHAIN_PLAN=str(self.root/'plan.json'), OWNER_APPROVAL_STATE=str(self.state))
        result = subprocess.run(['bash', str(SUP/'ledger-approval-check.sh'), '--merge', '7', head,
                                 CHAIN.OWNER.match(block)[1]], env=env, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_exact_wire_json_and_snapshot_reader_preserve_receipt(self):
        r = self.request(); u = self.update(r)
        raw = json.dumps(u, ensure_ascii=True, indent=2).encode()
        envelope = b'{"ok":true,"result":['+raw+b']}'
        updates = tg.raw_updates(envelope)
        self.assertEqual(updates[0].raw, raw)
        self.transport.updates = updates; self.bridge.poll_once()
        self.assertEqual((self.state/'owner-telegram/10.json').read_bytes(), raw)
        span, block = self.extra_blocks()[0]
        tg.set_mode(self.state, 'telegram-only', self.owner())
        inputs = {}
        def reader(path, missing=None):
            inputs[str(path)] = path.read_bytes() if path.exists() else missing
            return inputs[str(path)]
        owner = self.owner(); owner.read_file = reader
        ref = 'ledger:'+CHAIN.OWNER.match(block)[1]+'#L'+span.split('-')[0]
        self.assertEqual(owner.block(ref), block)
        self.assertEqual(set(inputs), {str(self.state/n) for n in
            ('owner-approval-mode', 'owner-approval-cutover.json', 'owner-telegram/10.json')})
        owner.read_file = lambda path, missing=None: inputs[str(path)]
        (self.state/'owner-telegram/10.json').unlink()
        self.assertEqual(owner.block(ref), block)

    def test_journal_and_outbox_crash_recovery_append_only_once(self):
        import owner_record
        r = self.request(); u = self.update(r)
        original = owner_record.atomic
        def crash(path, raw):
            if Path(path) == self.root/'chain.tsv': raise OSError('simulated chain install failure')
            return original(path, raw)
        with patch.object(owner_record, 'atomic', side_effect=crash):
            with self.assertRaises(OSError): self.deliver(u)
        self.assertTrue((self.root/'ledger.owner-record.pending.json').exists())
        self.bridge = self.make(); self.deliver(u)
        self.assertEqual(len(self.extra_blocks()), 1)
        self.assertFalse((self.root/'ledger.owner-record.pending.json').exists())
        data = json.loads(self.bridge.store.read_text())
        q = data['questions'][r['id']]
        q['status'] = 'recording'  # crash after record, before durable outbox receipt
        self.bridge.store.write_text(json.dumps(data))
        self.bridge = self.make(); self.deliver(u)
        self.assertEqual(len(self.extra_blocks()), 1)

    def test_manual_writer_retains_distinct_line_numbers_in_same_second(self):
        from owner_record import record
        receipts = [record(self.root/'ledger', self.root/'chain.tsv', self.root/'plan.json',
                           'S1', self.question, 'اعتمد', timestamp='2026-11-12T12:00:00Z') for _ in range(2)]
        self.assertEqual([r['line'] for r in receipts], [2313, 2314])
        self.assertEqual(len(self.extra_blocks()), 2)

    def test_failed_notification_never_rolls_back_or_duplicates_ledger(self):
        r = self.request()
        original = self.transport.__call__
        def transport(method, payload):
            if method == 'answerCallbackQuery': raise tg.HTTPFailure(400)
            return original(method, payload)
        self.bridge.injected_transport = transport
        self.deliver(self.update(r))
        self.bridge = self.make(); self.deliver(self.update(r))
        self.assertEqual(len(self.extra_blocks()), 1)
        self.assertIn('notification-failed', (self.state/'owner-telegram.audit.jsonl').read_text())

    def test_callback_ack_precedes_ledger_and_failed_old_ack_is_never_retried(self):
        r = self.request(); events = []
        original_record = tg.record; original_transport = self.transport.__call__
        def transport(method, payload):
            if method == 'answerCallbackQuery':
                events.append('ack')
                self.assertEqual(payload['text'], 'تم الاستلام، جارٍ التسجيل والتطبيق')
                raise tg.HTTPFailure(400, description='Bad Request: query is too old and response timeout expired')
            return original_transport(method, payload)
        def record(*args, **kwargs):
            events.append('ledger')
            self.assertEqual(events, ['ack', 'ledger'])
            return original_record(*args, **kwargs)
        self.bridge.injected_transport = transport
        with patch.object(tg, 'record', side_effect=record): self.deliver(self.update(r))
        self.bridge = self.make(); self.bridge.injected_transport = transport
        self.deliver(self.update(r)); self.transport.updates = []; self.bridge.poll_once()
        self.assertEqual(events, ['ack', 'ledger'])
        self.assertFalse(self.stored_question(r)['notification_pending'])
        self.assertEqual(len(self.extra_blocks()), 1)

    def test_rejected_callback_ack_is_neutral_and_never_records(self):
        r = self.request(); u = self.update(r); u['callback_query']['from']['id'] = 999
        self.deliver(u); self.deliver(u)
        acks = [p for m, p in self.transport.calls if m == 'answerCallbackQuery']
        self.assertEqual([p['text'] for p in acks], ['تعذّر قبول هذا الرد.'])
        self.assertEqual(self.extra_blocks(), [])

    def test_all_accepted_callbacks_in_batch_ack_before_first_ledger_write(self):
        r = self.request(); second = self.bridge.ask('S2', self.question)
        self.transport.updates = [self.update(r, 10), self.update(second, 11)]
        original_record = tg.record
        def record(*args, **kwargs):
            acks = [p['callback_query_id'] for m, p in self.transport.calls if m == 'answerCallbackQuery']
            self.assertEqual(acks, ['cb10', 'cb11'])
            return original_record(*args, **kwargs)
        with patch.object(tg, 'record', side_effect=record): self.bridge.poll_once()
        self.assertEqual(len(self.extra_blocks()), 2)

    def test_ack_is_not_repeated_after_crash_during_record(self):
        r = self.request(); u = self.update(r)
        with patch.object(tg, 'record', side_effect=OSError('fixture crash')):
            with self.assertRaises(OSError): self.deliver(u)
        self.bridge = self.make(); self.deliver(u)
        self.assertEqual(len([1 for m, _ in self.transport.calls if m == 'answerCallbackQuery']), 1)
        self.assertEqual(len(self.extra_blocks()), 1)

    def test_already_modified_edit_400_finishes_legacy_notification(self):
        r = self.request(); self.deliver(self.update(r))
        data = self.bridge.load(); q = data['questions'][r['id']]
        q.pop('notified_text_sha256'); q['notification_pending'] = True
        self.bridge.save(data); self.transport.updates = []
        original = self.transport.__call__; edits = []
        def transport(method, payload):
            if method == 'editMessageText':
                edits.append(payload)
                raise tg.HTTPFailure(400, description='Bad Request: message is not modified: specified new message content is exactly the same')
            return original(method, payload)
        self.bridge.injected_transport = transport
        self.bridge.poll_once(); self.bridge = self.make(); self.bridge.injected_transport = transport
        self.bridge.poll_once()
        self.assertEqual(len(edits), 1)
        self.assertFalse(self.stored_question(r)['notification_pending'])

    def test_successful_edit_not_retried_when_result_notification_retries(self):
        r = self.scope_request(); original = self.transport.__call__; sends = []
        def transport(method, payload):
            if method == 'sendMessage' and 'تم تطبيق' in payload['text']:
                sends.append(payload)
                if len(sends) == 1: raise tg.HTTPFailure(400)
            return original(method, payload)
        self.bridge.injected_transport = transport
        with patch.object(self.bridge, 'unhold'):
            self.deliver(self.update(r)); self.transport.updates = []; self.bridge.poll_once()
        self.assertEqual(len(sends), 2)
        self.assertEqual(len([1 for m, _ in self.transport.calls if m == 'editMessageText']), 1)
        self.assertFalse(self.stored_question(r)['notification_pending'])

    def test_telegram_only_fails_closed_without_boundary_or_on_archive_identity_change(self):
        from owner_record import record
        receipt = record(self.root/'ledger', self.root/'chain.tsv', self.root/'plan.json', 'S1', self.question, 'اعتمد')
        (self.state/'owner-approval-mode').write_text('telegram-only\n')
        with self.assertRaises((OSError, ValueError)): self.owner().block(receipt['reference'])
        (self.state/'owner-approval-mode').write_text('both\n')
        self.deliver(self.update(self.request()))
        span, block = self.extra_blocks()[-1]
        ref = 'ledger:'+CHAIN.OWNER.match(block)[1]+'#L'+span.split('-')[0]
        # Even a matching recomputed archive hash must not admit another sender.
        archive = self.state/'owner-telegram/10.json'; oldraw = archive.read_bytes()
        u = json.loads(oldraw); u['callback_query']['from']['id'] = 456
        raw = json.dumps(u).encode(); archive.write_bytes(raw)
        ledger = self.root/'ledger'
        ledger.write_text(ledger.read_text().replace(hashlib.sha256(oldraw).hexdigest(), hashlib.sha256(raw).hexdigest()))
        plan = json.loads((self.root/'plan.json').read_text())
        (self.root/'chain.tsv').write_text(CHAIN.encode(CHAIN.inventory(ledger.read_text(), plan)))
        with self.assertRaises(ValueError): self.owner().block(ref)

    def test_plan_scope_and_queue_receipts_reject_new_manual_blocks_in_mode(self):
        from owner_record import record
        from plan_scope import effective_expected_files
        from queue_registry import receipt
        tg.set_mode(self.state, 'telegram-only', self.owner())
        question = 'Approve plan scope for S1 EXPECTED_FILES: ["docs/x.md"]?'
        r = record(self.root/'ledger', self.root/'chain.tsv', self.root/'plan.json', 'PLAN-SCOPE S1', question, 'اعتمد')
        result = effective_expected_files(dict(slice_id='S1', expected_files=['docs/old.md']), self.owner())
        self.assertIn('TELEGRAM', result['error'])
        self.assertEqual(result['expected_files'], ['docs/old.md'])
        with self.assertRaisesRegex(ValueError, 'TELEGRAM'): receipt(self.owner(), r['reference'])

    def test_light_gate_standing_approval_cannot_bypass_mode(self):
        from owner_record import record
        from plan_heavy import light_basis
        tg.set_mode(self.state, 'telegram-only', self.owner())
        question = '(20a) global light gate?'
        record(self.root/'ledger', self.root/'chain.tsv', self.root/'plan.json', 'LIGHT-GATE', question, 'اعتمد')
        # Historical standing light grants are grandfathered. Isolate the new
        # candidate while retaining the real chain and channel verification.
        owner = self.owner(); original = owner.blocks
        owner.blocks = lambda: original()[14:]
        with self.assertRaisesRegex(ValueError, 'TELEGRAM'):
            light_basis(owner, dict(title='fixture', user=dict(login='bot')), [])

    def test_owner_grant_rejects_manual_then_accepts_telegram_in_mode(self):
        import subprocess
        from owner_record import record
        from sup.tests.test_polish3_b1_prep import function
        repo = 'Khalid9814/baloot-platform'
        question = 'Add to EXPECTED_FILES for '+repo+' #7: ["docs/x.md"]?'
        tg.set_mode(self.state, 'telegram-only', self.owner())
        r = record(self.root/'ledger', self.root/'chain.tsv', self.root/'plan.json', 'ACTION', question, 'اعتمد')
        def grant(ref):
            (self.state/'owner-scope-7').write_text(json.dumps(dict(operation='scope', repo=repo, pr=7,
                paths=['docs/x.md'], evidence_url=ref)))
            script = function('owner_grant')+'\nD="$TOOLS"; S="$STATE"; R='+repo+'\nowner_grant scope 7 "" ""'
            return subprocess.run(['bash', '-c', script], text=True, capture_output=True,
                env=dict(os.environ, TOOLS=str(SUP.parent), STATE=str(self.state), BALOOT_HOST='khalidWorks',
                         BALOOT_OWNER_LEDGER=str(self.root/'ledger'), OWNER_CHAIN=str(self.root/'chain.tsv')))
        result = grant(r['reference']); self.assertNotEqual(result.returncode, 0)
        self.assertIn('TELEGRAM', result.stderr)
        request = self.bridge.ask('ACTION', question); self.question = question
        self.deliver(self.update(request))
        span, block = self.extra_blocks()[-1]
        result = grant('ledger:'+CHAIN.OWNER.match(block)[1]+'#L'+span.split('-')[0])
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_merge_admission_rejects_new_manual_and_accepts_telegram_after_switch(self):
        import subprocess
        from owner_record import record
        head = 'b'*40; key = 'MERGE-APPROVAL pr=#7 head='+head
        question = 'Merge #7 head='+head[:12]+'?'
        tg.set_mode(self.state, 'telegram-only', self.owner())
        r = record(self.root/'ledger', self.root/'chain.tsv', self.root/'plan.json', key, question, 'اعتمد')
        env = dict(os.environ, LEDGER=str(self.root/'ledger'), OWNER_CHAIN=str(self.root/'chain.tsv'),
                   OWNER_CHAIN_PLAN=str(self.root/'plan.json'), OWNER_APPROVAL_STATE=str(self.state))
        def check(stamp):
            return subprocess.run(['bash', str(SUP/'ledger-approval-check.sh'), '--merge', '7', head, stamp],
                                  env=env, text=True, capture_output=True)
        self.assertNotEqual(check(r['timestamp']).returncode, 0)
        request = self.bridge.ask(key, question); self.question = question
        # Different timestamp avoids the strict parser's deliberate same-tuple ambiguity rule.
        with patch('owner_record.datetime') as date:
            date.now.return_value.strftime.return_value = '2026-11-12T23:59:59Z'
            self.deliver(self.update(request))
        span, block = self.extra_blocks()[-1]
        result = check(CHAIN.OWNER.match(block)[1])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.owner().exact('MERGE-APPROVAL', 7, head, '',
            'ledger:'+CHAIN.OWNER.match(block)[1]+'#L'+span.split('-')[0]))

    def test_config_symlink_unreadable_and_boolean_owner_ids_refuse(self):
        self.config.rename(self.root/'real-fake.env'); self.config.symlink_to(self.root/'real-fake.env')
        with self.assertRaises(tg.Refused): self.request()
        self.config.unlink(); self.config = self.root/'real-fake.env'; self.bridge = self.make()
        original_open = tg.os.open
        def unreadable(path, *args, **kwargs):
            if Path(path) == self.config: raise PermissionError('fake')
            return original_open(path, *args, **kwargs)
        with patch.object(tg.os, 'open', side_effect=unreadable):
            with self.assertRaises(tg.Refused): self.request()
        r = self.request(); u = self.update(r); u['callback_query']['from']['id'] = True
        self.deliver(u); self.assertEqual(self.extra_blocks(), [])

    def test_mode_toggle_cannot_grandfather_post_cutover_manual_blocks(self):
        from owner_record import record
        tg.set_mode(self.state, 'telegram-only', self.owner())
        tg.set_mode(self.state, 'both', self.owner())
        r = record(self.root/'ledger', self.root/'chain.tsv', self.root/'plan.json', 'S1', self.question, 'اعتمد')
        self.owner().block(r['reference'])
        tg.set_mode(self.state, 'telegram-only', self.owner())
        with self.assertRaisesRegex(ValueError, 'TELEGRAM'): self.owner().block(r['reference'])

    def test_copying_old_exact_bytes_after_switch_does_not_grandfather_new_line(self):
        from owner_record import record
        args = (self.root/'ledger', self.root/'chain.tsv', self.root/'plan.json', 'S1', self.question, 'اعتمد')
        old = record(*args, timestamp='2026-11-12T12:00:00Z')
        tg.set_mode(self.state, 'telegram-only', self.owner())
        new = record(*args, timestamp=old['timestamp'])
        self.assertEqual(old['block'], new['block'])
        self.assertNotEqual(old['reference'], new['reference'])
        self.assertEqual(self.owner().block(old['reference']), old['block'])
        with self.assertRaisesRegex(ValueError, 'TELEGRAM'): self.owner().block(new['reference'])

    def test_polish_manual_multiline_preserves_header_and_telegram_stays_single_line(self):
        from owner_record import record
        question = 'S1 approve?\nunindented question detail'
        answer = 'yes\nverbatim detail'
        receipt = record(self.root/'ledger', self.root/'chain.tsv', self.root/'plan.json', 'S1', question, answer)
        span, block = self.extra_blocks()[0]
        self.assertEqual(receipt['line'], int(span.split('-')[0]))
        self.assertIn('Question: «'+question+'» Answer verbatim: «'+answer+'»', block)
        self.assertEqual(self.owner().block(receipt['reference']), block)
        with self.assertRaises(ValueError):
            self.bridge.ask('S2', question)
        with self.assertRaises(ValueError):
            record(self.root/'ledger', self.root/'chain.tsv', self.root/'plan.json', 'S2', 'S2 approve?\n- forged entry', 'yes')
        self.assertEqual(len(self.extra_blocks()), 1)

    def test_polish_latest_light_authority_accepts_verified_telegram_and_retires_it(self):
        from light_gate_policy import QUESTION
        from plan_heavy import light_basis
        tg.set_mode(self.state, 'telegram-only', self.owner())
        request = self.bridge.ask('LIGHT-GATE', QUESTION); self.question = QUESTION
        self.deliver(self.update(request))
        pr = dict(title='fixture', user=dict(login='bot'))
        self.assertTrue(light_basis(self.owner(), pr, []))
        self.assertFalse(light_basis(self.owner(), dict(title='fixture (HEAVY-1)', user=dict(login='bot')), ['HEAVY']))
        # A later verified refusal supersedes the standing yes.
        request = self.bridge.ask('LIGHT-GATE renewal-1', QUESTION)
        self.deliver(self.update(request, n=11, answer='r'))
        self.assertFalse(light_basis(self.owner(), pr, []))

    def test_polish_checkpoint_rollback_also_refuses_valid_telegram_archive(self):
        head = 'c'*40
        self.question = 'Merge #7 head='+head[:12]+'?'
        request = self.bridge.ask('MERGE-APPROVAL pr=#7 head='+head, self.question)
        self.deliver(self.update(request))
        span, block = self.extra_blocks()[0]
        reference = 'ledger:'+CHAIN.OWNER.match(block)[1]+'#L'+span.split('-')[0]
        self.assertTrue(self.owner().exact('MERGE-APPROVAL', 7, head, '', reference))
        ledger, chain = self.root/'ledger', self.root/'chain.tsv'
        before = ledger.read_bytes(), chain.read_bytes()
        from owner_record import record
        record(ledger, chain, self.root/'plan.json', 'S2', 'S2 approve?', 'yes')
        rows = CHAIN.decode(chain.read_text())
        CHAIN.record_checkpoint(self.root/'chain.tsv.checkpoint.json', rows[-1][3], 'chat:later-completed-echo')
        ledger.write_bytes(before[0]); chain.write_bytes(before[1])
        with self.assertRaises(ValueError):
            self.owner().exact('MERGE-APPROVAL', 7, head, '', reference)

    def test_transport_exceptions_do_not_expose_token_urls(self):
        import urllib.error
        transport = tg.Transport('FAKE_TOKEN')
        opener = type('Opener', (), {'open': lambda *_args, **_kw:
                      (_ for _ in ()).throw(urllib.error.URLError('https://example.invalid/botFAKE_TOKEN/getUpdates'))})()
        transport.opener = opener
        with self.assertRaises(tg.Refused) as error: transport('getUpdates', {})
        self.assertNotIn('FAKE_TOKEN', str(error.exception))
        self.assertNotIn('https://', str(error.exception))

    def test_transport_classifies_edit_not_modified_from_HTTP_400_body_without_leaking_it(self):
        import io
        import urllib.error
        transport = tg.Transport('FAKE_TOKEN')
        body = json.dumps(dict(description='Bad Request: message is not modified')).encode()
        failure = urllib.error.HTTPError('https://example.invalid/botFAKE_TOKEN/editMessageText', 400,
                                         'bad request', {}, io.BytesIO(body))
        transport.opener = type('Opener', (), {'open': lambda *_args, **_kw:
                                 (_ for _ in ()).throw(failure)})()
        with self.assertRaises(tg.HTTPFailure) as raised: transport('editMessageText', {})
        self.assertTrue(raised.exception.not_modified)
        self.assertNotIn('FAKE_TOKEN', str(raised.exception))
        self.assertNotIn('message is not modified', str(raised.exception))

    def continuation_request(self, incident=True):
        from owner_continuation import question, incident_digest
        from pr_lifecycle import save
        # Never invoke the live owner-ask subprocess from Telegram fixtures.
        ask = patch.object(tg.Bridge, 'ask_stopped_continuations')
        ask.start(); self.addCleanup(ask.stop)
        (self.state/'fixcount-1726').write_text('10')
        (self.state/'fix-round-limit').write_text('3')
        escalation = self.state/'ESCALATE-1726'
        escalation.write_text('1726 nochange-owner incident\n'); os.utime(escalation, (1, 1))
        digest = incident_digest(self.state, 1726)
        save(self.state/'pr-lifecycle-1726.json', dict(epoch=0, count=3, signature='', regate='',
             stopped=True, grant='', incident_sha256=digest))
        self.question = question(tg.REPO, 1726, 10, 3, digest if incident else '')
        return self.bridge.ask('UNRELATED-KEY', self.question)

    def assert_continue_release(self, release, update_id=10):
        row = json.loads((self.state/'pr-lifecycle-1726.json').read_text())
        release.assert_called_once_with(1726, dict(grant=row['grant'], epoch=1,
            handled=f'ESCALATE-1726.handled-telegram-{update_id}',
            escalation_sha256=hashlib.sha256(b'1726 nochange-owner incident\n').hexdigest()))

    def test_continue_canonical_accept_uses_real_verifier_and_central_lifecycle(self):
        request = self.continuation_request()
        with patch.object(self.bridge, 'unhold') as release:
            self.deliver(self.update(request))
        self.assert_continue_release(release)
        grant = json.loads((self.state/'owner-continue-1726').read_text())
        self.assertEqual(grant, dict(operation='continue', repo=tg.REPO, pr=1726, checkpoint=10,
            allowance=3, incident_sha256=tg.continue_grant(self.question)['incident_sha256'],
            evidence_url=self.stored_question(request)['receipt']['reference']))
        row = json.loads((self.state/'pr-lifecycle-1726.json').read_text())
        self.assertEqual((row['stopped'], row['epoch'], row['count']), (False, 1, 0))
        self.assertEqual((self.state/'nochange-count-1726').read_text(), '0\n')
        self.assertTrue(list((self.state/'owner-grants').glob('continue-1726-*.json')))
        self.assertIn('continue-applied', (self.state/'owner-telegram.audit.jsonl').read_text())

    def test_continue_noncanonical_incident_missing_refuses_L2999_form(self):
        request = self.continuation_request(incident=False)
        with patch.object(self.bridge, 'unhold') as release:
            self.deliver(self.update(request))
        release.assert_not_called()
        self.assertFalse((self.state/'owner-continue-1726').exists())
        self.assertTrue(json.loads((self.state/'pr-lifecycle-1726.json').read_text())['stopped'])
        self.assertIn('required incident hash missing', (self.root/'baloot-log.txt').read_text())
        for text in [self.question.replace('#1726', '#01726'), self.question.replace('checkpoint=10', 'checkpoint=010'),
                     self.question.replace('for 3', 'for 03'), self.question.replace('repairs for', 'repairs  for'),
                     self.question.replace(tg.REPO, 'other/repo')]:
            self.assertIsNone(tg.continue_grant(text))

    def defer_continue(self):
        r = self.continuation_request()
        with patch.object(self.bridge, 'unhold', side_effect=tg.ReleaseDeferred('PR state changed during sync; release deferred')):
            self.deliver(self.update(r))
        self.transport.updates = []
        self.assertEqual(self.stored_question(r)['application'], 'release-deferred')
        self.assertTrue((self.state/'ESCALATE-1726').is_file())
        return r

    def test_continue_deferred_release_retries_on_poll_without_replaying_grant(self):
        r = self.defer_continue()
        before = (self.state/'pr-lifecycle-1726.json').read_bytes()
        receipt = next((self.state/'owner-grants').iterdir()).read_bytes()
        self.bridge = self.make()
        with patch.object(self.bridge, 'unhold') as release:
            self.bridge.poll_once(); self.bridge.poll_once()
        self.assert_continue_release(release)
        self.assertEqual(self.stored_question(r)['application'], 'applied')
        self.assertEqual((self.state/'pr-lifecycle-1726.json').read_bytes(), before)
        self.assertEqual(next((self.state/'owner-grants').iterdir()).read_bytes(), receipt)
        self.assertEqual(len(self.extra_blocks()), 1)

    def externally_released_continue(self):
        request = self.exhaust_continue()
        data = self.bridge.load(); q = data['questions'][request['id']]
        (self.state/'ESCALATE-1726').rename(q['handled'])
        # Model the old false failure after a completed external release.
        q.update(application='failed', completion_pending=False, notification_pending=False,
                 application_message='تم استلام الاعتماد لكن تعذّر تطبيقه: regular open escalation required; handled destination must be absent')
        self.bridge.save(data)
        self.transport.calls.clear()
        return request

    def test_already_released_grant_reconciles_before_any_attempt_and_notifies_once(self):
        request = self.externally_released_continue()
        # Later repair work must not force replay of the consumed continuation.
        (self.state/'fixcount-1726').write_text('11')
        with patch.object(tg.Bridge, 'command', return_value=json.dumps(dict(labels=[dict(name='autopilot:needs-fix')]))) as view, \
                patch.object(tg.Bridge, 'unhold') as release, \
                patch.object(tg.Bridge, 'apply_continue') as apply:
            for _ in range(3): self.bridge = self.make(); self.bridge.poll_once()
        release.assert_not_called(); apply.assert_not_called()
        view.assert_called_once_with(['gh', 'pr', 'view', '1726', '-R', tg.REPO, '--json', 'labels'], timeout=30)
        q = self.stored_question(request)
        self.assertEqual((q['application'], q['release_attempts'], q['completion_pending']), ('applied', 3, False))
        self.assertEqual([p['text'] for m, p in self.transport.calls if m == 'sendMessage'], [tg.result_message(q)])
        rows = [json.loads(s) for s in (self.state/'owner-telegram.audit.jsonl').read_text().splitlines()]
        self.assertEqual(sum(r['event'] == 'continue-applied' for r in rows), 1)
        self.assertEqual(sum(r['event'] == 'release-attempt' for r in rows), 3)

    def test_new_unrelated_escalation_is_preserved_and_never_fails_the_prior_approval(self):
        for held in (False, True):
            with self.subTest(held=held):
                fixture = Telegram(); fixture.setUp()
                try:
                    request = fixture.externally_released_continue()
                    escalation = fixture.state/'ESCALATE-1726'
                    escalation.write_text('primary-evidence-collection new incident\n')
                    labels = [dict(name='autopilot:hold')] if held else []
                    with patch.object(fixture.bridge, 'command', return_value=json.dumps(dict(labels=labels))), \
                            patch.object(fixture.bridge, 'unhold') as release:
                        fixture.bridge.poll_once(); fixture.bridge.poll_once()
                    release.assert_not_called()
                    q = fixture.stored_question(request)
                    self.assertEqual(q['application'], 'release-unrelated')
                    self.assertEqual(escalation.read_text(), 'primary-evidence-collection new incident\n')
                    self.assertTrue(Path(q['handled']).is_file())
                    notices = [p['text'] for m, p in fixture.transport.calls if m == 'sendMessage']
                    self.assertEqual(notices, [tg.result_message(q)])
                    self.assertNotIn('تعذّر', notices[0])
                finally: fixture.doCleanups()

    def test_new_incident_between_grant_and_first_release_cannot_be_renamed(self):
        request = self.continuation_request(); original_release = self.bridge.release
        def new_incident(data, q, pr, operation):
            self.assertIn('release_binding', q)
            (self.state/'ESCALATE-1726').write_text('primary-evidence-collection')
            return original_release(data, q, pr, operation)
        with patch.object(self.bridge, 'release', side_effect=new_incident), patch.object(self.bridge, 'unhold') as release:
            self.deliver(self.update(request))
        release.assert_not_called()
        q = self.stored_question(request)
        self.assertEqual(q['application'], 'release-unrelated')
        self.assertEqual((self.state/'ESCALATE-1726').read_text(), 'primary-evidence-collection')
        self.assertFalse(Path(q['handled']).exists())

    def test_reconciliation_waits_for_authoritative_labels_without_releasing_again(self):
        request = self.externally_released_continue()
        with patch.object(tg.Bridge, 'command', side_effect=tg.Refused('GitHub unavailable')), \
                patch.object(tg.Bridge, 'unhold') as release:
            for _ in range(3): self.bridge = self.make(); self.bridge.poll_once()
        release.assert_not_called()
        q = self.stored_question(request)
        self.assertEqual(q['application'], 'release-unconfirmed')
        self.assertEqual(len([1 for m, _ in self.transport.calls if m == 'sendMessage']), 1)
        with patch.object(self.bridge, 'command', return_value=json.dumps(dict(labels=[dict(name='autopilot:needs-fix')]))), \
                patch.object(tg.time, 'time', return_value=self.stored_question(request)['release_reconcile_after']), \
                patch.object(self.bridge, 'unhold') as release:
            self.bridge.poll_once(); self.bridge.poll_once()
        release.assert_not_called()
        self.assertEqual(self.stored_question(request)['application'], 'applied')
        self.assertEqual(len([1 for m, _ in self.transport.calls if m == 'sendMessage']), 2)

    def test_reconciliation_requires_exact_handled_binding_and_resumed_epoch(self):
        for change in ('hash', 'grant', 'epoch', 'stopped', 'receipt', 'original-open'):
            with self.subTest(change=change):
                fixture = Telegram(); fixture.setUp()
                try:
                    request = fixture.externally_released_continue()
                    q = fixture.stored_question(request)
                    if change == 'hash': Path(q['handled']).write_text('different incident')
                    elif change == 'receipt': next((fixture.state/'owner-grants').iterdir()).unlink()
                    elif change == 'original-open': (fixture.state/'ESCALATE-1726').write_bytes(Path(q['handled']).read_bytes())
                    else:
                        path = fixture.state/'pr-lifecycle-1726.json'; row = json.loads(path.read_text())
                        if change == 'epoch': row['epoch'] += 1
                        elif change == 'grant': row['grant'] = 'f'*64
                        else: row['stopped'] = True
                        path.write_text(json.dumps(row))
                    with patch.object(fixture.bridge, 'command') as view, patch.object(fixture.bridge, 'unhold') as release:
                        fixture.bridge.poll_once()
                    view.assert_not_called(); release.assert_not_called()
                    self.assertEqual(fixture.stored_question(request)['application'], 'failed')
                    self.assertFalse(any(m == 'sendMessage' for m, _ in fixture.transport.calls))
                finally: fixture.doCleanups()

    def test_continue_legacy_L3000_failed_deferral_is_recovered_by_next_poll(self):
        r = self.defer_continue(); data = self.bridge.load(); q = data['questions'][r['id']]
        q.update(application='failed', completion_pending=False,
                 application_message='تم استلام الاعتماد لكن تعذّر تطبيقه: PR state changed during sync; release deferred')
        for key in ('release_binding', 'release_attempts'): q.pop(key)
        self.bridge.save(data); self.bridge = self.make()
        with patch.object(self.bridge, 'apply_continue', side_effect=AssertionError('must not replay')), \
             patch.object(self.bridge, 'unhold') as release:
            self.bridge.poll_once(); self.bridge.poll_once()
        self.assert_continue_release(release)
        self.assertEqual(self.stored_question(r)['application'], 'applied')
        self.assertEqual(json.loads((self.state/'pr-lifecycle-1726.json').read_text())['epoch'], 1)

    def test_continue_release_retries_are_bounded_across_restarts(self):
        r = self.defer_continue()
        with patch.object(tg.Bridge, 'unhold', side_effect=tg.ReleaseDeferred('sync unavailable')) as release:
            for _ in range(5): self.bridge = self.make(); self.bridge.poll_once()
        self.assertEqual(release.call_count, 2)
        q = self.stored_question(r)
        self.assertEqual((q['application'], q['release_attempts'], q['completion_pending']), ('release-deferred', 3, False))
        self.assertEqual(len(self.extra_blocks()), 1)
        self.assertTrue((self.state/'ESCALATE-1726').is_file())
        self.assertIn('sync unavailable', q['application_message'])
        self.assertIn('PR #1726', q['application_message'])
        terminal = [p for m,p in self.transport.calls if m == 'sendMessage' and p['text'] == tg.result_message(q)]
        self.assertEqual(len(terminal), 1)

    def exhaust_continue(self):
        r = self.defer_continue()
        with patch.object(tg.Bridge, 'unhold', side_effect=tg.ReleaseDeferred('exact sync unavailable')):
            self.bridge.poll_once(); self.bridge.poll_once()
        self.assertEqual(self.stored_question(r)['release_attempts'], 3)
        return r

    def test_deadline_retries_exhausted_grant_once_and_notifies_success_once(self):
        r = self.exhaust_continue()
        before = (self.state/'pr-lifecycle-1726.json').read_bytes()
        receipt = next((self.state/'owner-grants').iterdir()).read_bytes()
        self.generation.return_value = 'b'*64
        calls = len(self.transport.calls)
        deadline = self.stored_question(r)['release_retry_after']
        with patch.object(tg.time, 'time', return_value=deadline), patch.object(tg.Bridge, 'unhold') as release:
            for _ in range(4): self.bridge = self.make(); self.bridge.poll_once()
        self.assert_continue_release(release)
        q = self.stored_question(r)
        self.assertEqual((q['application'], q['release_attempts'], q['release_generation']), ('applied', 1, 'b'*64))
        self.assertEqual((self.state/'pr-lifecycle-1726.json').read_bytes(), before)
        self.assertEqual(next((self.state/'owner-grants').iterdir()).read_bytes(), receipt)
        self.assertEqual(len(self.extra_blocks()), 1)
        notices = [p for m,p in self.transport.calls[calls:] if m == 'sendMessage']
        self.assertEqual([p['text'] for p in notices], [tg.result_message(q)])
        rows = [json.loads(s) for s in (self.state/'owner-telegram.audit.jsonl').read_text().splitlines()]
        attempts = [row for row in rows if row['event'] == 'release-attempt']
        self.assertEqual([(row['generation'], row['attempt']) for row in attempts],
                         [('a'*64, 1), ('a'*64, 2), ('a'*64, 3), ('b'*64, 1)])
        self.assertEqual(sum(row['event'] == 'result-notified' and row['application'] == 'applied' for row in rows), 1)

    def test_scheduled_exhaustion_deduplicates_notice_and_code_churn_cannot_renew(self):
        r = self.exhaust_continue()
        self.generation.return_value = 'b'*64
        calls = len(self.transport.calls)
        reason = 'unhold.sh exit_code=3; stderr=PR #1726 has a worker/claim; release refused\n'
        deadline = self.stored_question(r)['release_retry_after']
        with patch.object(tg.time, 'time', return_value=deadline), \
                patch.object(tg.Bridge, 'unhold', side_effect=tg.ReleaseDeferred(reason)) as release:
            for _ in range(6): self.bridge = self.make(); self.bridge.poll_once()
            self.assertEqual(release.call_count, 3)
            self.generation.return_value = 'a'*64
            self.bridge.poll_once()
            self.assertEqual(release.call_count, 3)
        q = self.stored_question(r)
        self.assertEqual(q['release_attempts'], 3)
        self.assertTrue((self.state/'ESCALATE-1726').is_file())
        notices = [p for m,p in self.transport.calls[calls:] if m == 'sendMessage']
        self.assertEqual(notices, [])
        self.assertIn(reason, q['release_error'])
        self.assertIn('رمز الخروج: 3', tg.result_message(q))
        self.assertNotIn(reason, tg.result_message(q))
        rows = [json.loads(s) for s in (self.state/'owner-telegram.audit.jsonl').read_text().splitlines()]
        self.assertEqual(sum(row['event'] == 'release-exhausted' for row in rows), 1)

    def test_exit_1_never_retried_after_new_generation(self):
        import subprocess
        r = self.defer_continue()
        run = subprocess.run
        def command(args, **kwargs):
            if args[:2] == ['bash', str(SUP/'unhold.sh')]:
                return subprocess.CompletedProcess(args, 1, '', 'label mutation outcome uncertain')
            return run(args, **kwargs)
        with patch.object(tg.subprocess, 'run', side_effect=command): self.bridge.poll_once()
        self.assertEqual(self.stored_question(r)['application'], 'failed')
        self.generation.return_value = 'b'*64
        with patch.object(tg.Bridge, 'unhold') as release, patch.object(tg.Bridge, 'command', return_value='{"labels":[]}') as view:
            for _ in range(3): self.bridge = self.make(); self.bridge.poll_once()
        release.assert_not_called(); self.assertEqual(view.call_count, 1)  # persisted readback backoff
        self.assertEqual(self.stored_question(r)['application'], 'release-unconfirmed')
        self.assertTrue((self.state/'ESCALATE-1726').is_file())

    def test_legacy_exhausted_L3000_parks_without_generation_based_renewal(self):
        r = self.exhaust_continue(); data = self.bridge.load(); q = data['questions'][r['id']]
        for key in ('release_generation', 'release_generations', 'release_exit_code', 'release_retry_after'): q.pop(key)
        q['release_error'] = 'sync exact snapshot refused: expected_generation='+('a'*64)+'; release deferred'
        self.bridge.save(data)
        with patch.object(tg.Bridge, 'unhold') as release:
            self.bridge.poll_once()
            release.assert_not_called()
            self.generation.return_value = 'b'*64
            self.bridge.poll_once()
            release.assert_not_called()
            deadline = self.stored_question(r)['release_retry_after']
            with patch.object(tg.time, 'time', return_value=deadline): self.bridge.poll_once()
        self.assert_continue_release(release)
        self.assertEqual(self.stored_question(r)['release_attempts'], 1)

    def test_exhausted_backfill_retries_on_deadline(self):
        r = self.exhaust_continue(); data = self.bridge.load()
        q = data['questions'].pop(r['id']); q.pop('message_id')
        data['continue_backfills'] = {q['receipt']['reference']: q}; self.bridge.save(data)
        self.generation.return_value = 'b'*64
        with patch.object(tg.time, 'time', return_value=q['release_retry_after']), \
                patch.object(tg.Bridge, 'unhold') as release:
            self.bridge.poll_once(); self.bridge.poll_once()
        self.assert_continue_release(release)
        self.assertEqual(self.bridge.load()['continue_backfills'][q['receipt']['reference']]['application'], 'applied')

    def test_retry_deadline_refuses_changed_exhausted_binding(self):
        for change in ('incident', 'epoch', 'receipt', 'stop', 'handled'):
            with self.subTest(change=change):
                fixture = Telegram(); fixture.setUp()
                try:
                    r = fixture.exhaust_continue()
                    if change == 'incident': (fixture.state/'ESCALATE-1726').write_text('new incident')
                    elif change == 'receipt': next((fixture.state/'owner-grants').iterdir()).unlink()
                    elif change == 'handled':
                        data = fixture.bridge.load(); data['questions'][r['id']]['handled'] += '-changed'
                        fixture.bridge.save(data)
                    else:
                        path = fixture.state/'pr-lifecycle-1726.json'; row = json.loads(path.read_text())
                        if change == 'epoch': row['epoch'] += 1
                        else: row['stopped'] = True
                        path.write_text(json.dumps(row))
                    fixture.generation.return_value = 'b'*64
                    deadline = fixture.stored_question(r)['release_retry_after']
                    with patch.object(tg.time, 'time', return_value=deadline), \
                            patch.object(tg.Bridge, 'unhold') as release: fixture.bridge.poll_once()
                    release.assert_not_called()
                    q = fixture.stored_question(r)
                    self.assertEqual((q['application'], q['release_attempts']),
                                     ('release-unrelated' if change in ('incident', 'epoch', 'stop') else 'failed', 3))
                    self.assertTrue((fixture.state/'ESCALATE-1726').is_file())
                    if change == 'incident':
                        self.assertEqual((fixture.state/'ESCALATE-1726').read_text(), 'new incident')
                        self.assertNotIn('تعذّر', tg.result_message(q))
                finally: fixture.doCleanups()

    def test_exhausted_release_sends_exact_command_diagnostic_once_and_keeps_incident(self):
        import subprocess
        r = self.defer_continue()
        before = (self.state/'pr-lifecycle-1726.json').read_bytes()
        incident = (self.state/'ESCALATE-1726').read_bytes()
        stderr = 'sync exact snapshot refused: expected_revision='+('a'*64)+'; received_revision='+('b'*64)+'\n'
        run = subprocess.run
        def command(args, **kwargs):
            if args[:2] == ['bash', str(SUP/'unhold.sh')]:
                return subprocess.CompletedProcess(args, 3, '', stderr)
            return run(args, **kwargs)
        with patch.object(tg.subprocess, 'run', side_effect=command):
            for _ in range(5): self.bridge = self.make(); self.bridge.poll_once()
        q = self.stored_question(r)
        self.assertEqual(q['release_attempts'], 3)
        self.assertFalse(q['completion_pending'])
        self.assertIn('exit_code=3', q['application_message'])
        self.assertIn(stderr, q['application_message'])
        self.assertFalse(q['result_notification_pending'])
        terminal = [p for m,p in self.transport.calls if m == 'sendMessage' and p['text'] == tg.result_message(q)]
        self.assertEqual(len(terminal), 1)
        rows = [json.loads(line) for line in (self.state/'owner-telegram.audit.jsonl').read_text().splitlines()]
        results = [row for row in rows if row['event'] == 'unhold-result']
        self.assertEqual(len(results), 2)
        self.assertTrue(all(row['exit_code'] == 3 and row['stderr'] == stderr for row in results))
        self.assertEqual((self.state/'ESCALATE-1726').read_bytes(), incident)
        self.assertFalse(list(self.state.glob('ESCALATE-1726.handled-telegram-*')))
        self.assertEqual((self.state/'pr-lifecycle-1726.json').read_bytes(), before)
        self.assertEqual(len(self.extra_blocks()), 1)

    def test_exhausted_backfill_reports_once_without_callback_message(self):
        r = self.defer_continue(); data = self.bridge.load()
        q = data['questions'].pop(r['id']); q.pop('message_id')
        data['continue_backfills'] = {q['receipt']['reference']: q}
        self.bridge.save(data)
        with patch.object(tg.Bridge, 'unhold', side_effect=tg.ReleaseDeferred('exact sync mismatch')):
            for _ in range(5): self.bridge = self.make(); self.bridge.poll_once()
        q = self.bridge.load()['continue_backfills'][q['receipt']['reference']]
        self.assertEqual(q['release_attempts'], 3)
        self.assertFalse(q['result_notification_pending'])
        terminal = [p for m,p in self.transport.calls if m == 'sendMessage' and p['text'] == tg.result_message(q)]
        self.assertEqual(len(terminal), 1)
        self.assertIn('exact sync mismatch', q['release_error'])
        self.assertIn('ثلاث محاولات', terminal[0]['text'])
        self.assertNotIn('exact sync mismatch', terminal[0]['text'])
        self.assertTrue((self.state/'ESCALATE-1726').is_file())

    def test_legacy_exhausted_release_recovers_own_audit_reason_without_fourth_attempt(self):
        r = self.defer_continue(); data = self.bridge.load(); q = data['questions'][r['id']]
        q.update(release_attempts=3, completion_pending=False, notification_pending=False,
                 result_notification_pending=False, application_message='old generic exhausted message')
        q.pop('release_error'); self.bridge.save(data)
        reason = 'sync exact snapshot refused: expected_revision='+('a'*64)+'; received_revision='+('b'*64)
        self.bridge.audit('release-deferred', line=q['receipt']['line'], update_id=q['pending']['update_id'], reason=reason)
        # A newer diagnostic for another decision must not be attributed here.
        self.bridge.audit('release-deferred', line=q['receipt']['line']+1, update_id=q['pending']['update_id'], reason='wrong decision')
        with patch.object(tg.Bridge, 'unhold', side_effect=AssertionError('no fourth attempt')):
            for _ in range(3): self.bridge = self.make(); self.bridge.poll_once()
        q = self.stored_question(r)
        self.assertEqual(q['release_attempts'], 3)
        self.assertTrue(q['release_exhausted_notice'])
        self.assertEqual(q['release_error'], reason)
        self.assertIn(reason, q['application_message'])
        terminal = [p for m,p in self.transport.calls if m == 'sendMessage' and p['text'] == tg.result_message(q)]
        self.assertEqual(len(terminal), 1)
        self.assertTrue((self.state/'ESCALATE-1726').is_file())

    def test_exhausted_notice_delivery_retries_after_restart_without_releasing_again(self):
        r = self.defer_continue()
        with patch.object(tg.Bridge, 'unhold', side_effect=tg.ReleaseDeferred('exact sync mismatch')) as release:
            self.bridge.poll_once()
            original = self.transport.__call__
            failed = []
            def notify_failure(method, payload):
                if method == 'sendMessage' and not failed:
                    failed.append(True)
                    self.transport.calls.append((method, copy.deepcopy(payload)))
                    raise tg.HTTPFailure(400)
                return original(method, payload)
            self.bridge.injected_transport = notify_failure
            self.bridge.poll_once()
        self.assertEqual(release.call_count, 2)
        q = self.stored_question(r); text = tg.result_message(q)
        self.assertTrue(q['result_notification_pending'])
        with patch.object(tg.Bridge, 'unhold', side_effect=AssertionError('no fourth attempt')):
            for _ in range(3): self.bridge = self.make(); self.bridge.poll_once()
        q = self.stored_question(r)
        self.assertFalse(q['result_notification_pending'])
        self.assertFalse(q['notification_pending'])
        attempts = [p for m,p in self.transport.calls if m == 'sendMessage' and p['text'] == text]
        self.assertEqual(len(attempts), 2)  # one refused send, one successful send
        self.assertTrue((self.state/'ESCALATE-1726').is_file())

    def test_continue_deferred_release_cannot_release_changed_incident_epoch_or_receipt(self):
        for change in ('incident', 'epoch', 'receipt', 'stop'):
            with self.subTest(change=change):
                # Isolate each authorization change with a fresh fixture.
                fixture = Telegram(); fixture.setUp()
                try:
                    r = fixture.defer_continue()
                    if change == 'incident':
                        path = fixture.state/'ESCALATE-1726'; path.write_text('new incident'); os.utime(path, (1, 1))
                    elif change == 'receipt': next((fixture.state/'owner-grants').iterdir()).unlink()
                    else:
                        path = fixture.state/'pr-lifecycle-1726.json'; row = json.loads(path.read_text())
                        if change == 'epoch': row['epoch'] += 1
                        else: row['stopped'] = True
                        path.write_text(json.dumps(row))
                    with patch.object(fixture.bridge, 'unhold') as release: fixture.bridge.poll_once()
                    release.assert_not_called()
                    q = fixture.stored_question(r)
                    self.assertEqual(q['application'], 'release-unrelated' if change in ('incident', 'epoch', 'stop') else 'failed')
                    self.assertTrue((fixture.state/'ESCALATE-1726').is_file())
                    if change == 'incident':
                        self.assertEqual((fixture.state/'ESCALATE-1726').read_text(), 'new incident')
                        self.assertNotIn('تعذّر', tg.result_message(q))
                finally: fixture.doCleanups()

    def assert_continue_verification_rollback(self, previous):
        request = self.continuation_request()
        marker = self.state/'owner-continue-1726'
        if previous is not None: marker.write_bytes(previous)
        before = (self.state/'pr-lifecycle-1726.json').read_bytes()
        with patch('owner_continuation.verify_grant', side_effect=ValueError('fixture verification refused')), \
             patch.object(self.bridge, 'unhold') as release:
            self.deliver(self.update(request))
        release.assert_not_called()
        self.assertEqual(marker.read_bytes() if marker.exists() else None, previous)
        self.assertEqual((self.state/'pr-lifecycle-1726.json').read_bytes(), before)
        self.assertIn('continue-refused', (self.state/'owner-telegram.audit.jsonl').read_text())

    def test_continue_verify_failure_removes_new_grant(self):
        self.assert_continue_verification_rollback(None)

    def test_continue_verify_failure_restores_previous_grant(self):
        self.assert_continue_verification_rollback(b'{"old":"grant"}')

    def test_continue_replay_refuses_after_restart_and_new_stop(self):
        request = self.continuation_request(); update = self.update(request)
        with patch.object(tg.Bridge, 'unhold') as release:
            self.deliver(update)
            marker = (self.state/'owner-continue-1726').read_bytes()
            from pr_lifecycle import transact
            transact(self.state, 1726, 'stop')
            escalation = self.state/'ESCALATE-1726'
            escalation.write_text('1726 nochange-owner incident\n'); os.utime(escalation, (1, 1))
            before = (self.state/'pr-lifecycle-1726.json').read_bytes()
            self.bridge = self.make(); self.deliver(update)
            q = self.stored_question(request)
            q.pop('application')  # even a lost outbox application flag cannot reuse the receipt
            q['pending']['update_id'] = 'different-outbox-id'
            with self.assertRaisesRegex(ValueError, 'replay'):
                self.bridge.apply_continue(self.bridge.load(), q, tg.continue_grant(self.question))
        self.assert_continue_release(release)
        self.assertEqual((self.state/'owner-continue-1726').read_bytes(), marker)
        self.assertEqual((self.state/'pr-lifecycle-1726.json').read_bytes(), before)

    def test_continue_backfills_preupgrade_recorded_only_approval_next_cycle(self):
        request = self.continuation_request()
        with patch.object(tg, 'APPLIERS', ((tg.pr_scope, 'apply_scope'),)):
            self.deliver(self.update(request))
        self.assertEqual(self.stored_question(request)['application'], 'recorded-only')
        self.transport.updates = []
        with patch.object(tg.Bridge, 'unhold') as release:
            self.bridge = self.make(); self.bridge.poll_once(); self.bridge.poll_once()
        self.assert_continue_release(release)
        self.assertEqual(self.stored_question(request)['application'], 'applied')

    def test_continue_backfills_ledger_without_outbox_and_never_replays(self):
        self.continuation_request()
        from owner_record import record
        receipt = record(self.root/'ledger', self.root/'chain.tsv', self.root/'plan.json',
                         'CONTINUE-1726', self.question, 'اعتمد')
        self.transport.updates = []
        with patch.object(tg.Bridge, 'unhold') as release:
            self.bridge.poll_once(); self.bridge = self.make(); self.bridge.poll_once()
        self.assert_continue_release(release, 'ledger-'+str(receipt['line']))
        self.assertEqual(json.loads((self.state/'owner-continue-1726').read_text())['evidence_url'], receipt['reference'])

    def test_continue_noncanonical_ledger_backfill_audits_once(self):
        self.continuation_request(incident=False)
        from owner_record import record
        receipt = record(self.root/'ledger', self.root/'chain.tsv', self.root/'plan.json',
                         'CONTINUE-1726-C10', self.question, 'اعتمد')
        self.transport.updates = []
        with patch.object(tg.Bridge, 'unhold') as release:
            self.bridge.poll_once(); self.bridge.poll_once()
        release.assert_not_called()
        self.assertFalse((self.state/'owner-continue-1726').exists())
        audits = [json.loads(s) for s in (self.state/'owner-telegram.audit.jsonl').read_text().splitlines()]
        self.assertEqual(len([a for a in audits if a['event']=='continue-refused' and a['line']==receipt['line']]), 1)


if __name__ == '__main__': unittest.main()
