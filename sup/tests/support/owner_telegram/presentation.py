"""Telegram: presentation methods; dependencies resolve through the public entry."""


class PresentationMethods:
    def test_each_question_type_has_deterministic_arabic_explanation_before_exact_canonical(self):
        from owner_continuation import question
        cases = [
            (question(self._test_api.tg.REPO, 1726, 10, 3, 'a'*64), ['PR #1726', 'نقطة التوقف 10', '3 جولات', '«اعتمد»', '«لا»']),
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
                self.assertEqual(explanation['text'], self._test_api.tg.arabic_explanation(canonical))
                self.assertNotIn('reply_markup', explanation)
                for text in expected: self.assertIn(text, explanation['text'])
                self.assertEqual(original['text'].encode(), canonical.encode())
                self.assertEqual('reply_markup' in original, bool(self._test_api.tg.callback_answers(canonical)))
                self.assertEqual(request['question'], canonical)
                self.assertEqual(request['question_sha256'], self._test_api.hashlib.sha256(canonical.encode()).hexdigest())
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
                with self.assertRaises(self._test_api.tg.Refused): self.bridge.ask(key, self.question)
                self.assertEqual(len(sends), fail_at)
                self.bridge = self.make()
                with self.assertRaises(self._test_api.tg.Refused): self.bridge.ask(key, self.question)
                self.assertEqual(len(sends), fail_at)

    def test_long_scope_explanation_is_split_without_changing_question(self):
        path = 'x'*3800+'.py'
        canonical = f'Add to EXPECTED_FILES for {self._test_api.tg.REPO} #1726: '+self._test_api.json.dumps([path])+'?'
        self.bridge.ask('long-scope', canonical)
        messages = [p['text'] for m, p in self.transport.calls if m == 'sendMessage']
        self.assertGreater(len(messages), 2)
        self.assertEqual(''.join(messages[:-1]), self._test_api.tg.arabic_explanation(canonical))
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
                    with self.assertRaises(self._test_api.tg.Refused): self.bridge.ask(key, self.question)
                    self.assertEqual(len(sends), fail_at)
                    qid = self._test_api.hashlib.sha256(key.encode()).hexdigest()
                    self.assertEqual(self.bridge.load()['questions'][qid]['status'], 'uncertain')
                    with self.assertRaises(self._test_api.tg.Refused): self.bridge.ask(key, self.question)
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
