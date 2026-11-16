"""Telegram: text answers methods; dependencies resolve through the public entry."""


class TextAnswersMethods:
    def test_typed_affirmation_cannot_close_a_conversational_owner_question(self):
        request = self.free_request()
        for uid, answer, mid in ((10, 'نعم', 80), (11, 'sure', 81), (12, 'تمام', 82), (13, 'ok', 83)):
            self.deliver(self.typed_update(request, n=uid, answer=answer, mid=mid))
        self.assertEqual(self.stored_question(request)['status'], 'sent')
        self.assertEqual(self.extra_blocks(), [])
        rows = [self._test_api.json.loads(s) for s in (self.state/'owner-telegram.audit.jsonl').read_text().splitlines()]
        refused = [r for r in rows if r.get('event') == 'refused' and r.get('update_id') in (10, 11, 12, 13)]
        self.assertEqual(len(refused), 4)
        self.assertTrue(all(r['validation_reason'] == 'typed conversational answer refused' for r in refused))
        self.deliver(self.typed_update(request, n=14, answer='المصدر docs/acceptance.md؛ النجاح 100%', mid=84))
        self.assertEqual(self.stored_question(request)['status'], 'answered')
        self.assertEqual(len(self.extra_blocks()), 1)

    def test_free_text_reply_records_verbatim_chained_receipt_consumed_by_agreement_inputs(self):
        from agreement_inputs import answered_inputs
        request = self.free_request()
        payload = self.transport.calls[1][1]
        self.assertNotIn('reply_markup', payload)
        self.assertEqual(payload['text'], self.question)
        self.assertIn('سؤال اتفاق للشريحة LR119-F0', self.transport.calls[0][1]['text'])
        update = self.typed_update(request)
        raw = self._test_api.json.dumps(update, ensure_ascii=True, indent=2).encode()
        update = self._test_api.tg.RawUpdate(update, raw)
        original_record = self._test_api.tg.record
        def recording(*args, **kwargs):
            self.assertFalse(any(p.get('text') == 'تم تسجيل جوابك.' for _, p in self.transport.calls))
            return original_record(*args, **kwargs)
        with self._test_api.patch.object(self._test_api.tg, 'record', side_effect=recording), \
                self._test_api.patch.object(self._test_api.tg, 'APPLIERS', ((lambda _: dict(pr=1726), 'apply_scope'),)), \
                self._test_api.patch.object(self.bridge, 'apply_scope') as scope, \
                self._test_api.patch.object(self.bridge, 'apply_continue') as continuation:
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
                rows = [self._test_api.json.loads(s) for s in (self.state/'owner-telegram.audit.jsonl').read_text().splitlines()]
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
        rows = [self._test_api.json.loads(s) for s in (self.state/'owner-telegram.audit.jsonl').read_text().splitlines()]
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
            question(self._test_api.tg.REPO, 1726, 10, 3),
            'Approve plan scope for S1 EXPECTED_FILES: ["scripts/a.py"]?',
            'Choose packet for S1: A (Codex) or B (Claude)?']
        with self._test_api.patch.object(self.bridge, 'apply_scope') as scope, self._test_api.patch.object(self.bridge, 'apply_continue') as continuation:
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
        request = self.free_request(); original = self._test_api.tg.record
        def crash_after_record(*args, **kwargs):
            original(*args, **kwargs)
            raise OSError('fixture crash after durable append')
        with self._test_api.patch.object(self._test_api.tg, 'record', side_effect=crash_after_record):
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
                raise self._test_api.tg.HTTPFailure(400)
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
        original_digest = self._test_api.hashlib.sha256((self.state/'owner-telegram/10.json').read_bytes()).hexdigest()
        for field in ('user', 'chat', 'reply-id', 'question', 'answer', 'empty', 'oversize', 'message-id', 'authority'):
            with self.subTest(field=field):
                forged = self._test_api.copy.deepcopy(update); message = forged['message']; candidate = block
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
                    candidate = candidate.replace(request['question'], text).replace(request['question_sha256'], self._test_api.hashlib.sha256(text.encode()).hexdigest())
                raw = self._test_api.json.dumps(forged, ensure_ascii=False).encode()
                (self.state/'owner-telegram/10.json').write_bytes(raw)
                candidate = candidate.replace(original_digest, self._test_api.hashlib.sha256(raw).hexdigest())
                with self.assertRaises(ValueError): require(candidate, [], self.state)

    def test_packet_choice_buttons_record_verified_selection(self):
        self.question = 'Choose packet for S1: A (Codex) or B (Claude)?'
        request = self.bridge.ask('PACKET-SELECTION S1 sha256='+'a'*64, self.question)
        keyboard = self.transport.calls[1][1]['reply_markup']['inline_keyboard'][0]
        self.assertEqual([b['text'] for b in keyboard], ['A (Codex)', 'B (Claude)'])
        self.deliver(self.update(request, answer='B'))
        span, block = self.extra_blocks()[0]
        self.assertIn('Answer verbatim: «B»', block)
        ref = 'ledger:'+self._test_api.CHAIN.OWNER.match(block)[1]+'#L'+span.split('-')[0]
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
